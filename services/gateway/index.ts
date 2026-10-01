// Gateway / BFF: unico ingresso del browser.
// Kafka -> materialized view in memoria + fan-out WebSocket; /api/ask = request-reply su Kafka; /api/history = query su ES.
import { Kafka, logLevel } from "kafkajs";

const SESSION = Number(process.env.SESSION_KEY ?? 9590);
const ES = process.env.ES ?? "http://elasticsearch:9200";
const kafka = new Kafka({ clientId: "gateway", brokers: [process.env.KAFKA ?? "kafka:9092"], logLevel: logLevel.WARN });
const producer = kafka.producer();
const consumer = kafka.consumer({ groupId: `gateway-${crypto.randomUUID()}` }); // gruppo privato: ogni gateway vede tutto

// ---- materialized view (snapshot inviato a ogni nuovo client) ----
const view = {
  drivers: {} as Record<number, any>,
  insights: {} as Record<number, any>,
  commentary: [] as any[],
  raceControl: [] as any[],
  weather: null as any,
  track: [] as [number, number, number][], // traccia del circuito (x, y, quota z) dalle prime posizioni di un pilota
};
let trackDriver: number | null = null;
const locations = new Map<number, any>(); // conflation: solo l'ultima posizione per pilota
const pending = new Map<string, (v: any) => void>(); // request-reply: correlation id -> resolver
const push = (arr: any[], v: any, max: number) => { arr.push(v); if (arr.length > max) arr.shift(); };

function apply(topic: string, v: any) {
  switch (topic) {
    case "f1.drivers": view.drivers[v.driver_number] = v; break;
    case "f1.insights": view.insights[v.driver_number] = v; break;
    case "f1.commentary": push(view.commentary, v, 40); break;
    case "f1.race_control": push(view.raceControl, v, 20); break;
    case "f1.weather": view.weather = v; break;
    case "f1.answers": pending.get(v.id)?.(v); pending.delete(v.id); return false;
    case "f1.location":
      locations.set(v.driver_number, v);
      trackDriver ??= v.driver_number;
      if (v.driver_number === trackDriver && view.track.length < 1500) view.track.push([v.x, v.y, v.z]);
      return false; // inviato a lotti dal timer
  }
  return true;
}

const server = Bun.serve({
  port: 3000,
  async fetch(req, srv) {
    const url = new URL(req.url);
    if (url.pathname === "/ws") return srv.upgrade(req) ? undefined : new Response("upgrade failed", { status: 400 });
    if (url.pathname === "/api/ask" && req.method === "POST") return ask((await req.json()).question);
    if (url.pathname === "/api/history") return history(Number(url.searchParams.get("driver")));
    if (url.pathname === "/health") return Response.json({ ok: true });
    const file = Bun.file(`public${url.pathname === "/" ? "/index.html" : url.pathname}`);
    return new Response((await file.exists()) ? file : Bun.file("public/index.html"));
  },
  websocket: {
    open(ws) { ws.subscribe("live"); ws.send(JSON.stringify({ topic: "snapshot", data: view })); },
    message() {},
  },
});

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

setInterval(() => {
  if (!locations.size) return;
  server.publish("live", JSON.stringify({ topic: "f1.location", data: [...locations.values()] }));
  locations.clear();
}, 200);

await producer.connect();
await consumer.connect();
await consumer.subscribe({ topics: ["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather"], fromBeginning: true });
await consumer.subscribe({ topics: ["f1.location", "f1.events", "f1.telemetry.agg", "f1.answers"], fromBeginning: false });
await consumer.run({
  eachMessage: async ({ topic, message }) => {
    let v: any;
    try { v = JSON.parse(message.value!.toString()); } catch { return; } // messaggio malformato: lo gestisce la DLQ a monte
    if (v.session_key !== SESSION) return;
    if (apply(topic, v)) server.publish("live", JSON.stringify({ topic, data: v }));
  },
});
console.log("gateway on :3000");
