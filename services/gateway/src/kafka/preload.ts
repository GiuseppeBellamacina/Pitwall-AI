import { lifecycle } from "../state/lifecycle";
import { S } from "../state/store";
import { kafka } from "./client";

/** Reads f1.session to its end first, so the current session and each start time are known before the other topics replay. */
export async function preloadLifecycle() {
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
