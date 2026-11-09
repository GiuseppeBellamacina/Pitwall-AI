// In-memory state of the gateway: one materialized view per session plus the race lifecycle, both rebuilt from Kafka.
// No I/O here, so the lifecycle and stale-message rules can be tested on their own (tests/).
import { Ghosts } from "./ghost";
import type { Lifecycle, View } from "./types";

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
