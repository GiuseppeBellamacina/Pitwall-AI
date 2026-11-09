// Gateway / BFF: Kafka -> in-memory views per session (state.ts) -> WebSocket; /api/ask is request-reply over Kafka,
// /api/history queries ES, scene/GLB/audio are proxied from geo and tts. The current session follows f1.session.
import { Kafka, logLevel } from "kafkajs";
import { audioName, authorized, cleanHistory, history, IMMUTABLE, proxy, validQuestion } from "./http";
import { apply, isStale, lifecycle, locations, remember, S, snapshot, telemetry, viewOf } from "./state";

const GEO = process.env.GEO ?? "http://geo:8000";
const TTS = process.env.TTS ?? "http://tts:8000";
const kafka = new Kafka({ clientId: "gateway", brokers: [process.env.KAFKA ?? "kafka:9092"], logLevel: logLevel.WARN });
const producer = kafka.producer();

const pending = new Map<string, (v: any) => void>(); // request-reply: correlation id -> resolver
const uiClients = new Set<unknown>(); // open WebSockets: the replayer holds the race until one UI is on screen

const server = Bun.serve({
  port: 3000,
  async fetch(req, srv) {
    const url = new URL(req.url);
    if (url.pathname === "/health") return Response.json({ ok: true }); // container healthcheck: never behind auth
    if (!authorized(req))
      return new Response("Autenticazione richiesta", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="PitWall"' } });
    if (url.pathname === "/ui") return Response.json({ clients: uiClients.size }); // polled by the replayer (race gate), which sends BASIC_AUTH
    if (url.pathname === "/ws") return srv.upgrade(req) ? undefined : new Response("upgrade failed", { status: 400 });
    if (url.pathname === "/api/ask" && req.method === "POST") {
      const body = await req.json().catch(() => null);
      return ask(body?.question, cleanHistory(body?.history));
    }
    if (url.pathname === "/api/history") return history(Number(url.searchParams.get("driver")), S.life.session);
    // the scene follows the current session (always revalidated); versioned assets (?session=&v=) are immutable
    if (url.pathname === "/api/scene")
      return proxy(`${GEO}/scene.json?session=${encodeURIComponent(url.searchParams.get("session") ?? S.life.session ?? "")}`, {
        gzip: true,
        cache: "no-cache",
      });
    if (url.pathname === "/api/buildings.glb") return proxy(`${GEO}/buildings.glb${url.search}`, { gzip: true, cache: IMMUTABLE });
    if (url.pathname === "/api/satellite.jpg") return proxy(`${GEO}/satellite.jpg${url.search}`, { cache: IMMUTABLE });
    if (url.pathname === "/api/satellite-low.jpg") return proxy(`${GEO}/satellite-low.jpg${url.search}`, { cache: IMMUTABLE });
    if (url.pathname.startsWith("/api/audio/")) {
      const name = audioName(url.pathname);
      return name ? proxy(`${TTS}/${name}`, { cache: IMMUTABLE }) : new Response(null, { status: 404 });
    }
    const file = Bun.file(`public${url.pathname === "/" ? "/index.html" : url.pathname}`);
    return new Response((await file.exists()) ? file : Bun.file("public/index.html"));
  },
  websocket: {
    perMessageDeflate: true, // JSON batches compress well: less bandwidth when the UI is remote
    open(ws) {
      uiClients.add(ws);
      ws.subscribe("live");
      ws.send(JSON.stringify({ topic: "snapshot", data: snapshot() }));
    },
    close(ws) {
      uiClients.delete(ws);
    },
    message() {},
  },
});

/** Request-reply over Kafka: publishes the question with a correlation id and waits up to 90 s for the answer. */
async function ask(question: unknown, turns: unknown[]) {
  if (!validQuestion(question)) return Response.json({ error: "domanda vuota o troppo lunga" }, { status: 400 });
  const id = crypto.randomUUID();
  const reply = new Promise((resolve) => {
    const timer = setTimeout(() => {
      pending.delete(id);
      resolve({ id, answer: "Timeout: il race engineer non ha risposto.", source: "timeout" });
    }, 90_000);
    pending.set(id, (v) => {
      clearTimeout(timer);
      resolve(v);
    });
  });
  try {
    await producer.send({
      topic: "f1.questions",
      messages: [{ key: id, value: JSON.stringify({ id, question, history: turns, session_key: S.life.session }) }],
    });
  } catch {
    pending.get(id)?.({ id, answer: "Kafka non raggiungibile.", source: "error" }); // clears the timer and the entry
    pending.delete(id);
  }
  return Response.json(await reply);
}

setInterval(() => {
  // every 200 ms: batched positions, telemetry and ghosts (latest value per driver)
  if (!locations.size || S.life.session == null) return;
  const view = viewOf(S.life.session);
  server.publish("live", JSON.stringify({ topic: "f1.location", data: [...locations.values()] }));
  server.publish("live", JSON.stringify({ topic: "f1.telemetry", data: [...telemetry.values()] }));
  server.publish(
    "live",
    JSON.stringify({
      topic: "ghost",
      data: view.ghosts
        .drivers()
        .map((n) => view.ghosts.position(n))
        .filter(Boolean),
    }),
  );
  locations.clear();
  telemetry.clear();
}, 200);

setInterval(() => {
  // every 2 s while it grows: the fallback circuit trace (a client may have connected before it existed)
  if (S.life.session == null) return;
  const track = viewOf(S.life.session).track;
  if (track.length === S.sentTrack) return;
  S.sentTrack = track.length;
  server.publish("live", JSON.stringify({ topic: "track", data: track }));
}, 2000);

/** Reads f1.session to its end first, so the current session and each start time are known before the other topics replay. */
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
        try {
          lifecycle(JSON.parse(message.value!.toString()), Number(message.timestamp));
        } catch {
          /* malformed */
        }
        S.preloadedUntil = Number(message.timestamp);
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
await consumer.subscribe({
  topics: ["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather", "f1.session"],
  fromBeginning: true,
});
await consumer.subscribe({ topics: ["f1.location", "f1.telemetry", "f1.timing", "f1.answers", "f1.audio"], fromBeginning: false });
await consumer.run({
  eachMessage: async ({ topic, message }) => {
    let v: any;
    try {
      v = JSON.parse(message.value!.toString());
    } catch {
      return;
    } // malformed: handled by the upstream DLQ
    const ts = Number(message.timestamp);
    if (topic === "f1.session") {
      if (ts <= S.preloadedUntil) return; // already applied by the preload
      if (lifecycle(v, ts)) {
        if (v.type === "session_start") server.publish("live", JSON.stringify({ topic: "snapshot", data: snapshot() }));
        else server.publish("live", JSON.stringify({ topic: "lifecycle", data: { ...S.life, serverNow: Date.now() } }));
      }
      return;
    }
    if (topic === "f1.answers") {
      pending.get(v.id)?.(v);
      pending.delete(v.id);
      return;
    }
    if (topic === "f1.audio") {
      server.publish("live", JSON.stringify({ topic, data: v }));
      return;
    }
    const s = v.session_key;
    if (isStale(s, ts)) return; // unknown session or a previous lap of the playlist
    remember(topic, v, ts);
    if (apply(topic, v, viewOf(s), s === S.life.session)) server.publish("live", JSON.stringify({ topic, data: v }));
  },
});
console.log("gateway on :3000");
