// Gateway / BFF: the browser's single entry point.
// Kafka -> in-memory materialized views (one per session) + WebSocket fan-out; /api/ask = request-reply
// over Kafka; /api/history = ES query; scene, satellite, GLB and audio are proxied from geo and tts.
// The current session is dynamic: it follows the race lifecycle published on f1.session.
import { timingSafeEqual } from "node:crypto";
import { Kafka, logLevel } from "kafkajs";
import { Ghosts } from "./ghost";

const ES = process.env.ES ?? "http://elasticsearch:9200";
const GEO = process.env.GEO ?? "http://geo:8000";
const TTS = process.env.TTS ?? "http://tts:8000";
// Optional HTTP Basic auth ("user:password") for a server reachable from the internet; unset = open (LAN/Tailscale).
const AUTH = process.env.BASIC_AUTH ? `Basic ${Buffer.from(process.env.BASIC_AUTH).toString("base64")}` : null;
const kafka = new Kafka({ clientId: "gateway", brokers: [process.env.KAFKA ?? "kafka:9092"], logLevel: logLevel.WARN });
const producer = kafka.producer();

/** Materialized view of one session, sent as a snapshot to every new client. */
type View = {
  drivers: Record<number, any>; insights: Record<number, any>; commentary: any[]; raceControl: any[]; weather: any;
  track: number[][]; // circuit trace (x, y, z) from the first positions of one driver (fallback when geo has no scene)
  trackDriver: number | null; ghosts: Ghosts;
  locations: Record<number, any>; // last known position per driver, so a client joining during a data gap (red flag) still sees the cars
};
const newView = (): View => ({ drivers: {}, insights: {}, commentary: [], raceControl: [], weather: null, track: [], trackDriver: null, ghosts: new Ghosts(), locations: {} });
const views = new Map<number, View>();

/** Race lifecycle as seen by the UI: phase, race card, timers (server epoch ms) and results. */
type Lifecycle = { session: number | null; phase: "idle" | "prestart" | "racing" | "finished"; card?: any; startAt?: number; results?: any; next?: any; nextAt?: number };
let life: Lifecycle = { session: null, phase: "idle" };
// Kafka timestamp of the latest session_start per session: older messages of the same session key
// belong to a previous lap of the playlist and are ignored.
const startedAt = new Map<number, number>();

// Low-rate messages seen in the last RECENT_MS: Kafka orders messages only within a partition, so the data
// of a race can be consumed just before its session_start; they are re-applied after the view is reset.
const RECENT_MS = 15_000;
const recent: { at: number; topic: string; v: any; ts: number }[] = [];
const LOW_RATE = new Set(["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather"]);

const locations = new Map<number, any>(); // conflation: only the latest position per driver
const telemetry = new Map<number, any>(); // same for telemetry (onboard HUD)
const pending = new Map<string, (v: any) => void>(); // request-reply: correlation id -> resolver
let sentTrack = 0; // track points already broadcast
let preloadedUntil = -1; // Kafka timestamp of the last f1.session event applied by the preload
/** Appends `v` to `arr`, dropping the oldest item beyond `max`. */
const push = (arr: any[], v: any, max: number) => { arr.push(v); if (arr.length > max) arr.shift(); };

/** View of a session, created on demand; only the 3 most recent sessions are kept. */
function viewOf(session: number) {
  let v = views.get(session);
  if (!v) {
    views.set(session, (v = newView()));
    while (views.size > 3) views.delete(views.keys().next().value!);
  }
  return v;
}

/** Snapshot sent to new clients and broadcast when a new session starts. */
function snapshot() {
  const v = life.session != null ? viewOf(life.session) : newView();
  const { ghosts: _g, trackDriver: _t, ...data } = v;
  return { ...data, lifecycle: { ...life, serverNow: Date.now() } };
}

/**
 * Advances the race lifecycle with an f1.session event.
 * @param e lifecycle event
 * @param ts Kafka timestamp of the event (ms)
 * @returns true if clients must be told (everything except the internal processor handshake)
 */
function lifecycle(e: any, ts: number) {
  switch (e.type) {
    case "session_start":
      startedAt.set(e.session_key, ts);
      const fresh = views.set(e.session_key, newView()).get(e.session_key)!; // a repeated race starts from a clean view
      for (const r of recent) if (r.v.session_key === e.session_key && r.ts >= ts) apply(r.topic, r.v, fresh, false);
      life = { session: e.session_key, phase: "prestart", card: e.card, startAt: e.start_in != null ? ts + e.start_in * 1000 : undefined };
      sentTrack = 0;
      return true;
    case "countdown": life = { ...life, startAt: ts + e.start_in * 1000 }; return true; // sent once the processor is ready
    case "race_start": life = { ...life, phase: "racing" }; return true;
    case "session_end":
      life = { ...life, phase: "finished", results: { classification: e.classification, fastest_lap: e.fastest_lap }, next: e.next, nextAt: ts + e.next_in * 1000 };
      return true;
  }
  return false;
}

/**
 * Updates the session's view with a Kafka message.
 * @param topic Kafka topic
 * @param v decoded message
 * @param view view of the message's session
 * @param current whether the message belongs to the current session (only then it is streamed)
 * @returns true if the message should be broadcast immediately, false if it is batched or internal
 */
function apply(topic: string, v: any, view: View, current: boolean) {
  switch (topic) {
    case "f1.drivers": view.drivers[v.driver_number] = v; break;
    case "f1.insights": view.insights[v.driver_number] = v; break;
    case "f1.commentary": push(view.commentary, v, 40); break;
    case "f1.race_control": push(view.raceControl, v, 20); break;
    case "f1.weather": view.weather = v; break;
    case "f1.timing":
      if (v.type === "lap" && v.date_start) view.ghosts.addLap(v.driver_number, Date.parse(v.date_start), v.lap_duration, v.is_pit_out_lap);
      return false;
    case "f1.telemetry": if (current) telemetry.set(v.driver_number, v); return false;
    case "f1.location":
      view.ghosts.addLocation(v.driver_number, Date.parse(v.date), v.x, v.y);
      view.locations[v.driver_number] = v;
      view.trackDriver ??= v.driver_number;
      if (v.driver_number === view.trackDriver && view.track.length < 1500) view.track.push([v.x, v.y, v.z]);
      if (current) locations.set(v.driver_number, v);
      return false; // sent in batches by the timer
  }
  return current;
}

const uiClients = new Set<unknown>(); // open WebSockets: the replayer holds the race until one UI is on screen

const server = Bun.serve({
  port: 3000,
  async fetch(req, srv) {
    const url = new URL(req.url);
    if (url.pathname === "/health") return Response.json({ ok: true }); // container healthcheck: never behind auth
    if (url.pathname === "/ui") return Response.json({ clients: uiClients.size }); // polled by the replayer (race gate), internal network only
    if (!authorized(req)) return new Response("Autenticazione richiesta", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="PitWall"' } });
    if (url.pathname === "/ws") return srv.upgrade(req) ? undefined : new Response("upgrade failed", { status: 400 });
    if (url.pathname === "/api/ask" && req.method === "POST") return ask((await req.json()).question);
    if (url.pathname === "/api/history") return history(Number(url.searchParams.get("driver")));
    // the scene follows the current session (always revalidated); versioned assets (?session=&v=) are immutable
    if (url.pathname === "/api/scene") return proxy(`${GEO}/scene.json?session=${url.searchParams.get("session") ?? life.session ?? ""}`, { gzip: true, cache: "no-cache" });
    if (url.pathname === "/api/buildings.glb") return proxy(`${GEO}/buildings.glb${url.search}`, { gzip: true, cache: IMMUTABLE });
    if (url.pathname === "/api/satellite.jpg") return proxy(`${GEO}/satellite.jpg${url.search}`, { cache: IMMUTABLE });
    if (url.pathname === "/api/satellite-low.jpg") return proxy(`${GEO}/satellite-low.jpg${url.search}`, { cache: IMMUTABLE });
    if (url.pathname.startsWith("/api/audio/")) return proxy(`${TTS}/${url.pathname.split("/").pop()}`, { cache: IMMUTABLE });
    const file = Bun.file(`public${url.pathname === "/" ? "/index.html" : url.pathname}`);
    return new Response((await file.exists()) ? file : Bun.file("public/index.html"));
  },
  websocket: {
    perMessageDeflate: true, // JSON batches compress well: less bandwidth when the UI is remote
    open(ws) { uiClients.add(ws); ws.subscribe("live"); ws.send(JSON.stringify({ topic: "snapshot", data: snapshot() })); },
    close(ws) { uiClients.delete(ws); },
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
  await producer.send({ topic: "f1.questions", messages: [{ key: id, value: JSON.stringify({ id, question, session_key: life.session }) }] });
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
 * Lap history of a driver for the current session, from Elasticsearch (daily indices).
 * @param driver driver number
 * @returns JSON array of `{ lap_number, lap_duration, is_pit_out_lap }`
 */
async function history(driver: number) {
  const r = await fetch(`${ES}/f1-timing-*/_search`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      size: 100, sort: [{ lap_number: "asc" }], _source: ["lap_number", "lap_duration", "is_pit_out_lap"],
      collapse: { field: "lap_number" }, // the same race may be indexed more than once (playlist loop)
      query: { bool: { filter: [{ term: { type: "lap" } }, { term: { driver_number: driver } }, { term: { session_key: life.session } }] } },
    }),
  }).then((r) => r.json()).catch(() => null);
  return Response.json((r?.hits?.hits ?? []).map((h: any) => h._source));
}

setInterval(() => { // every 200 ms: batched positions, telemetry and ghosts (latest value per driver)
  if (!locations.size || life.session == null) return;
  const view = viewOf(life.session);
  server.publish("live", JSON.stringify({ topic: "f1.location", data: [...locations.values()] }));
  server.publish("live", JSON.stringify({ topic: "f1.telemetry", data: [...telemetry.values()] }));
  server.publish("live", JSON.stringify({ topic: "ghost", data: view.ghosts.drivers().map((n) => view.ghosts.position(n)).filter(Boolean) }));
  locations.clear();
  telemetry.clear();
}, 200);

setInterval(() => { // every 2 s while it grows: the fallback circuit trace (a client may have connected before it existed)
  if (life.session == null) return;
  const track = viewOf(life.session).track;
  if (track.length === sentTrack) return;
  sentTrack = track.length;
  server.publish("live", JSON.stringify({ topic: "track", data: track }));
}, 2000);

/**
 * Reads f1.session up to its current end before anything else, so the current session and the
 * start time of every session are known when the other topics are replayed from the beginning.
 */
async function preloadLifecycle() {
  const admin = kafka.admin();
  await admin.connect();
  const [{ high }] = await admin.fetchTopicOffsets("f1.session").catch(() => [{ high: "0" }] as any);
  await admin.disconnect();
  if (Number(high) === 0) return;
  const c = kafka.consumer({ groupId: `gateway-boot-${crypto.randomUUID()}` });
  await c.connect();
  await c.subscribe({ topics: ["f1.session"], fromBeginning: true });
  await new Promise<void>((done) => {
    c.run({
      eachMessage: async ({ message }) => {
        try { lifecycle(JSON.parse(message.value!.toString()), Number(message.timestamp)); } catch { /* malformed */ }
        preloadedUntil = Number(message.timestamp);
        if (Number(message.offset) >= Number(high) - 1) done();
      },
    });
  });
  await c.disconnect();
}

await producer.connect();
await preloadLifecycle();
const consumer = kafka.consumer({ groupId: `gateway-${crypto.randomUUID()}` }); // private group: every gateway instance sees every message
await consumer.connect();
await consumer.subscribe({ topics: ["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather", "f1.session"], fromBeginning: true });
await consumer.subscribe({ topics: ["f1.location", "f1.telemetry", "f1.timing", "f1.answers", "f1.audio"], fromBeginning: false });
await consumer.run({
  eachMessage: async ({ topic, message }) => {
    let v: any;
    try { v = JSON.parse(message.value!.toString()); } catch { return; } // malformed: handled by the upstream DLQ
    const ts = Number(message.timestamp);
    if (topic === "f1.session") {
      if (ts <= preloadedUntil) return; // already applied by the preload
      if (lifecycle(v, ts)) {
        if (v.type === "session_start") server.publish("live", JSON.stringify({ topic: "snapshot", data: snapshot() }));
        else server.publish("live", JSON.stringify({ topic: "lifecycle", data: { ...life, serverNow: Date.now() } }));
      }
      return;
    }
    if (topic === "f1.answers") { pending.get(v.id)?.(v); pending.delete(v.id); return; }
    if (topic === "f1.audio") { server.publish("live", JSON.stringify({ topic, data: v })); return; }
    const s = v.session_key;
    if (s == null || ts < (startedAt.get(s) ?? 0)) return; // unknown session or a previous lap of the playlist
    if (LOW_RATE.has(topic)) {
      recent.push({ at: Date.now(), topic, v, ts });
      while (recent.length && recent[0].at < Date.now() - RECENT_MS) recent.shift();
    }
    if (apply(topic, v, viewOf(s), s === life.session)) server.publish("live", JSON.stringify({ topic, data: v }));
  },
});
console.log("gateway on :3000");
