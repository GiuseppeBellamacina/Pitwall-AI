import { resolveAnswer } from "../http/ask";
import { server } from "../server";
import { apply } from "../state/apply";
import { lifecycle } from "../state/lifecycle";
import { isStale, remember, S, snapshot, viewOf } from "../state/store";
import { kafka } from "./client";

/** Feeds the in-memory views from Kafka and forwards what the UI must see. */
export async function startConsumer() {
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
        resolveAnswer(v);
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
}
