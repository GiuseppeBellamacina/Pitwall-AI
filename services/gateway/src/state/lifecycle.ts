import { apply } from "./apply";
import { newView, recent, S, startedAt, views } from "./store";

/** Advances the race lifecycle with an f1.session event; true when the UI must be told. */
export function lifecycle(e: any, ts: number) {
  switch (e.type) {
    case "session_start": {
      startedAt.set(e.session_key, ts);
      const fresh = views.set(e.session_key, newView()).get(e.session_key)!; // a repeated race starts from a clean view
      for (const r of recent) if (r.v.session_key === e.session_key && r.ts >= ts) apply(r.topic, r.v, fresh, false);
      S.life = {
        session: e.session_key,
        phase: "prestart",
        card: e.card,
        speed: e.speed,
        startAt: e.start_in != null ? ts + e.start_in * 1000 : undefined,
      };
      S.sentTrack = 0;
      return true;
    }
    case "speed":
      S.life = { ...S.life, speed: e.speed };
      return true;
    case "countdown":
      S.life = { ...S.life, startAt: ts + e.start_in * 1000, speed: e.speed ?? S.life.speed };
      return true; // sent once the processor is ready
    case "race_start":
      S.life = { ...S.life, phase: "racing" };
      return true;
    case "session_end":
      S.life = {
        ...S.life,
        phase: "finished",
        results: { classification: e.classification, fastest_lap: e.fastest_lap },
        next: e.next,
        nextAt: ts + e.next_in * 1000,
      };
      return true;
  }
  return false;
}
