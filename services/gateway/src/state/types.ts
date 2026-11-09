import type { Ghosts } from "./ghost";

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
  still: Record<number, { x: number; y: number; t: number }>; // where each car was when it last moved (race time): a long stand-still = retired
  locations: Record<number, any>; // last known position per driver, so a client joining during a data gap (red flag) still sees the cars
};

/** Race lifecycle as seen by the UI: phase, race card, timers (server epoch ms) and results. */
export type Lifecycle = {
  session: number | null;
  phase: "idle" | "prestart" | "racing" | "finished";
  card?: any;
  startAt?: number;
  speed?: number; // replay speed set by the replayer (x1..x5)
  results?: any;
  next?: any;
  nextAt?: number;
};
