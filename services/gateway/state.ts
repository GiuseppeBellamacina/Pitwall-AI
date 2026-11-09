// In-memory state of the gateway: one materialized view per session plus the race lifecycle, both rebuilt from Kafka.
// No I/O here, so the lifecycle and stale-message rules can be tested on their own (state.test.ts).
import { Ghosts } from "./ghost";

/** Materialized view of one session, sent as a snapshot to every new client. */
export type View = {
  drivers: Record<number, any>;
  insights: Record<number, any>;
  commentary: any[];
  raceControl: any[];
  weather: any;
  track: number[][]; // circuit trace (x, y, z) from the first positions of one driver (fallback when geo has no scene)
  trackDriver: number | null;
  ghosts: Ghosts;
  locations: Record<number, any>; // last known position per driver, so a client joining during a data gap (red flag) still sees the cars
};
export const newView = (): View => ({
  drivers: {},
  insights: {},
  commentary: [],
  raceControl: [],
  weather: null,
  track: [],
  trackDriver: null,
  ghosts: new Ghosts(),
  locations: {},
});

/** Race lifecycle as seen by the UI: phase, race card, timers (server epoch ms) and results. */
export type Lifecycle = {
  session: number | null;
  phase: "idle" | "prestart" | "racing" | "finished";
  card?: any;
  startAt?: number;
  results?: any;
  next?: any;
  nextAt?: number;
};

export const views = new Map<number, View>();
// Kafka timestamp of the latest session_start per session: older messages of that key are a previous playlist loop.
export const startedAt = new Map<number, number>();
export const locations = new Map<number, any>(); // conflation: only the latest position per driver
export const telemetry = new Map<number, any>(); // same for telemetry (onboard HUD)
/** Mutable scalars, wrapped so every module sees the same values. */
export const S = {
  life: { session: null, phase: "idle" } as Lifecycle,
  sentTrack: 0, // track points already broadcast
  preloadedUntil: -1, // Kafka timestamp of the last f1.session event applied by the preload
};

// Kafka orders only within a partition, so a race's data can arrive just before its session_start: keep the last RECENT_MS and re-apply after the reset.
export const RECENT_MS = 15_000;
export const recent: { at: number; topic: string; v: any; ts: number }[] = [];
export const LOW_RATE = new Set(["f1.drivers", "f1.insights", "f1.commentary", "f1.race_control", "f1.weather"]);

/** Remembers a low-rate message for the replay after a session_start. */
export function remember(topic: string, v: any, ts: number) {
  if (!LOW_RATE.has(topic)) return;
  recent.push({ at: Date.now(), topic, v, ts });
  while (recent.length && recent[0].at < Date.now() - RECENT_MS) recent.shift();
}

/** True for a message of an unknown session or older than its latest session_start (a previous playlist loop). */
export const isStale = (session: number | null | undefined, ts: number) => session == null || ts < (startedAt.get(session) ?? 0);

const push = (arr: any[], v: any, max: number) => {
  arr.push(v);
  if (arr.length > max) arr.shift();
};

/** View of a session, created on demand; only the 3 most recent sessions are kept. */
export function viewOf(session: number) {
  let v = views.get(session);
  if (!v) {
    v = newView();
    views.set(session, v);
    while (views.size > 3) views.delete(views.keys().next().value!);
  }
  return v;
}

/** Snapshot sent to new clients and broadcast when a new session starts. */
export function snapshot() {
  const v = S.life.session != null ? viewOf(S.life.session) : newView();
  const { ghosts: _g, trackDriver: _t, ...data } = v;
  return { ...data, lifecycle: { ...S.life, serverNow: Date.now() } };
}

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
        startAt: e.start_in != null ? ts + e.start_in * 1000 : undefined,
      };
      S.sentTrack = 0;
      return true;
    }
    case "countdown":
      S.life = { ...S.life, startAt: ts + e.start_in * 1000 };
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

/** Updates the session's view with a Kafka message; true when it must be forwarded to the UI as is. */
export function apply(topic: string, v: any, view: View, current: boolean) {
  switch (topic) {
    case "f1.drivers":
      view.drivers[v.driver_number] = v;
      break;
    case "f1.insights":
      view.insights[v.driver_number] = v;
      break;
    case "f1.commentary":
      push(view.commentary, v, 40);
      break;
    case "f1.race_control":
      push(view.raceControl, v, 20);
      break;
    case "f1.weather":
      view.weather = v;
      break;
    case "f1.timing":
      if (v.type === "lap" && v.date_start) view.ghosts.addLap(v.driver_number, Date.parse(v.date_start), v.lap_duration, v.is_pit_out_lap);
      return false;
    case "f1.telemetry":
      if (current) telemetry.set(v.driver_number, v);
      return false;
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
