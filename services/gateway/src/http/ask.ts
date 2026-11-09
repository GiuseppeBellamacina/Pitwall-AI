import { producer } from "../kafka/client";
import { S } from "../state/store";
import { validQuestion } from "./validate";

const pending = new Map<string, (v: any) => void>(); // request-reply: correlation id -> resolver

/** Called with every message of f1.answers: wakes the request that is waiting for it. */
export function resolveAnswer(v: any) {
  pending.get(v.id)?.(v);
  pending.delete(v.id);
}

/** Request-reply over Kafka: publishes the question with a correlation id and waits up to 90 s for the answer. */
export async function ask(question: unknown, turns: unknown[]) {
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
