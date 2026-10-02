// Gateway / BFF: the browser's single entry point.
// Kafka -> in-memory materialized view + WebSocket fan-out; /api/ask = request-reply over Kafka; /api/history = ES query.
import { timingSafeEqual } from "node:crypto";
import { Kafka, logLevel } from "kafkajs";
import { Ghosts } from "./ghost";

const SESSION = Number(process.env.SESSION_KEY ?? 9590);
const ES = process.env.ES ?? "http://elasticsearch:9200";
const GEO = process.env.GEO ?? "http://geo:8000";
const TTS = process.env.TTS ?? "http://tts:8000";
// Optional HTTP Basic auth ("user:password") for a server reachable from the internet; unset = open (LAN/Tailscale).
const AUTH = process.env.BASIC_AUTH ? `Basic ${Buffer.from(process.env.BASIC_AUTH).toString("base64")}` : null;
const kafka = new Kafka({ clientId: "gateway", brokers: [process.env.KAFKA ?? "kafka:9092"], logLevel: logLevel.WARN });
const producer = kafka.producer();
const consumer = kafka.consumer({ groupId: `gateway-${crypto.randomUUID()}` }); // private group: every gateway instance sees every message

// Materialized view, sent as a snapshot to every new client.
const view = {
  drivers: {} as Record<number, any>,
  insights: {} as Record<number, any>,
  commentary: [] as any[],
  raceControl: [] as any[],
  weather: null as any,
  track: [] as [number, number, number][], // circuit trace (x, y, z) from the first positions of one driver
};
let trackDriver: number | null = null;
const locations = new Map<number, any>(); // conflation: only the latest position per driver
const telemetry = new Map<number, any>(); // same for telemetry (onboard HUD)
const ghosts = new Ghosts();
const pending = new Map<string, (v: any) => void>(); // request-reply: correlation id -> resolver
/** Appends `v` to `arr`, dropping the oldest item beyond `max`. */
const push = (arr: any[], v: any, max: number) => { arr.push(v); if (arr.length > max) arr.shift(); };

/**
 * Updates the materialized view with a Kafka message.
 * @param topic Kafka topic
 * @param v decoded message
 * @returns true if the message should be broadcast immediately, false if it is batched or internal
 */
function apply(topic: string, v: any) {
  switch (topic) {
    case "f1.drivers": view.drivers[v.driver_number] = v; break;
    case "f1.insights": view.insights[v.driver_number] = v; break;
    case "f1.commentary": push(view.commentary, v, 40); break;
    case "f1.race_control": push(view.raceControl, v, 20); break;
    case "f1.timing":
      if (v.type === "lap" && v.date_start) ghosts.addLap(v.driver_number, Date.parse(v.date_start), v.lap_duration, v.is_pit_out_lap);
      return false;
    case "f1.telemetry": telemetry.set(v.driver_number, v); return false;
    case "f1.weather": view.weather = v; break;
    case "f1.answers": pending.get(v.id)?.(v); pending.delete(v.id); return false;
    case "f1.location":
      locations.set(v.driver_number, v);
      ghosts.addLocation(v.driver_number, Date.parse(v.date), v.x, v.y);
      trackDriver ??= v.driver_number;
      if (v.driver_number === trackDriver && view.track.length < 1500) view.track.push([v.x, v.y, v.z]);
      return false; // sent in batches by the timer
  }
  return true;
}

const server = Bun.serve({
  port: 3000,
  async fetch(req, srv) {
    const url = new URL(req.url);
    if (url.pathname === "/health") return Response.json({ ok: true }); // container healthcheck: never behind auth
    if (!authorized(req)) return new Response("Autenticazione richiesta", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="PitWall"' } });
    if (url.pathname === "/ws") return srv.upgrade(req) ? undefined : new Response("upgrade failed", { status: 400 });
    if (url.pathname === "/api/ask" && req.method === "POST") return ask((await req.json()).question);
    if (url.pathname === "/api/history") return history(Number(url.searchParams.get("driver")));
    // the scene changes with the session: always revalidate; versioned assets (?v=) are immutable
    if (url.pathname === "/api/scene") return proxy(`${GEO}/scene.json`, { gzip: true, cache: "no-cache" });
    if (url.pathname === "/api/buildings.glb") return proxy(`${GEO}/buildings.glb`, { gzip: true, cache: IMMUTABLE });
    if (url.pathname === "/api/satellite.jpg") return proxy(`${GEO}/satellite.jpg`, { cache: IMMUTABLE });
    if (url.pathname === "/api/satellite-low.jpg") return proxy(`${GEO}/satellite-low.jpg`, { cache: IMMUTABLE });
    if (url.pathname.startsWith("/api/audio/")) return proxy(`${TTS}/${url.pathname.split("/").pop()}`, { cache: IMMUTABLE });
    const file = Bun.file(`public${url.pathname === "/" ? "/index.html" : url.pathname}`);
    return new Response((await file.exists()) ? file : Bun.file("public/index.html"));
  },
  websocket: {
    perMessageDeflate: true, // JSON batches compress well: less bandwidth when the UI is remote
    open(ws) { ws.subscribe("live"); ws.send(JSON.stringify({ topic: "snapshot", data: view })); },
    message() {},
  },
});

/**
 * Request-reply over Kafka: publishes the question with a correlation id and waits up to 90 s for the answer.
 * @param question user question
 * @returns JSON response with the answer (or a timeout answer)
 */
async function ask(question: string) {
  if (!question?.trim()) return Response.json({ error: "domanda vuota" }, { status: 400 });
  const id = crypto.randomUUID();
  const reply = new Promise((resolve) => {
    pending.set(id, resolve);
    setTimeout(() => pending.delete(id) && resolve({ id, answer: "Timeout: il race engineer non ha risposto.", source: "timeout" }), 90_000);
  });
  await producer.send({ topic: "f1.questions", messages: [{ key: id, value: JSON.stringify({ id, question, session_key: SESSION }) }] });
  return Response.json(await reply);
}

const IMMUTABLE = "public, max-age=31536000, immutable";

/**
 * Checks the optional Basic auth credentials (constant-time comparison).
 * Browsers resend the cached credentials for same-origin requests, WebSocket upgrade included.
 * @param req incoming request
 * @returns true if auth is disabled or the credentials match
 */
function authorized(req: Request) {
  if (!AUTH) return true;
  const got = Buffer.from(req.headers.get("authorization") ?? "");
  const want = Buffer.from(AUTH);
  return got.length === want.length && timingSafeEqual(got, want);
}

/**
 * Proxies an internal service so the browser only talks to the gateway.
 * @param target internal URL
 * @param opts `gzip` compresses the body (scene JSON, GLB); `cache` is the Cache-Control value
 */
async function proxy(target: string, opts: { gzip?: boolean; cache?: string } = {}) {
  const r = await fetch(target).catch(() => null);
  if (!r?.ok) return new Response(null, { status: r?.status ?? 502 });
  const headers: Record<string, string> = { "Content-Type": r.headers.get("Content-Type") ?? "application/octet-stream", "Cache-Control": opts.cache ?? "no-cache" };
  if (!opts.gzip) return new Response(r.body, { headers });
  return new Response(Bun.gzipSync(new Uint8Array(await r.arrayBuffer())), { headers: { ...headers, "Content-Encoding": "gzip" } });
}

/**
 * Lap history of a driver for the current session, from Elasticsearch.
 * @param driver driver number
 * @returns JSON array of `{ lap_number, lap_duration, is_pit_out_lap }`
 */
async function history(driver: number) {
  const r = await fetch(`${ES}/f1-timing/_search`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      size: 100, sort: [{ lap_number: "asc" }], _source: ["lap_number", "lap_duration", "is_pit_out_lap"],
      query: { bool: { filter: [{ term: { type: "lap" } }, { term: { driver_number: driver } }, { term: { session_key: SESSION } }] } },
    }),
  }).then((r) => r.json()).catch(() => null);
  return Response.json((r?.hits?.hits ?? []).map((h: any) => h._source));
}

setInterval(() => { // every 200 ms: batched positions, telemetry and ghosts (latest value per driver)
  if (!locations.size) return;
  server.publish("live", JSON.stringify({ topic: "f1.location", data: [...locations.values()] }));
  server.publish("live", JSON.stringify({ topic: "f1.telemetry", data: [...telemetry.values()] }));
  server.publish("live", JSON.stringify({ topic: "ghost", data: ghosts.drivers().map((n) => ghosts.position(n)).filter(Boolean) }));
  locations.clear();
  telemetry.clear();
}, 200);

await producer.connect();
await consumer.connect();
await consumer.subscribe({ topics: ["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather"], fromBeginning: true });
await consumer.subscribe({ topics: ["f1.location", "f1.telemetry", "f1.timing", "f1.answers", "f1.audio"], fromBeginning: false });
await consumer.run({
  eachMessage: async ({ topic, message }) => {
    let v: any;
    try { v = JSON.parse(message.value!.toString()); } catch { return; } // malformed: handled by the upstream DLQ
    if (v.session_key !== SESSION) return;
    if (apply(topic, v)) server.publish("live", JSON.stringify({ topic, data: v }));
  },
});
console.log("gateway on :3000");
