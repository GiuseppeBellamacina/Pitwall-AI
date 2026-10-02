import { useEffect, useReducer, useState } from "react";

export type Insight = {
  driver_number: number; pos: number; gap: number | null; interval: number | null; lap: number; compound: string;
  tyre_age: number; deg: number | null; pace: number | null; pit_prob: number; undercut: boolean;
  last: number | null; best: number | null; pits: number;
};
export type Driver = { driver_number: number; name_acronym: string; full_name: string; last_name?: string; team_name: string; team_colour: string };
type Commentary = { date: string; text: string; source: "llm" | "template" };
export type Loc = { driver_number: number; x: number; y: number; z?: number };
export type Telemetry = { driver_number: number; speed: number; rpm: number; n_gear: number; throttle: number; brake: number; drs: number };
export type Ghost = { driver_number: number; x: number; y: number; delta: number };

/** Live race state, built from the gateway snapshot and WebSocket updates. */
type State = {
  connected: boolean;
  drivers: Record<number, Driver>;
  insights: Record<number, Insight>;
  commentary: Commentary[];
  raceControl: { date: string; message: string }[];
  weather: { date?: string; air_temperature: number; track_temperature: number; rainfall: number } | null;
  track: number[][]; // [x, y, z]
  locations: Record<number, Loc>;
  telemetry: Record<number, Telemetry>;
  ghosts: Record<number, Ghost>;
  audio: { url: string; text: string } | null;
};

const initial: State = { connected: false, drivers: {}, insights: {}, commentary: [], raceControl: [], weather: null, track: [], locations: {}, telemetry: {}, ghosts: {}, audio: null };
/** Merges rows into a record keyed by driver number (on top of `prev`). */
const byDriver = <T extends { driver_number: number }>(rows: T[], prev: Record<number, T> = {}) => {
  const out = { ...prev };
  for (const r of rows) out[r.driver_number] = r;
  return out;
};
/** Appends `v` and keeps only the last `n` items. */
const last = <T,>(arr: T[], v: T, n: number) => [...arr, v].slice(-n);

/** Applies one gateway message (`{ topic, data }`) to the live state. */
function reducer(s: State, m: { topic: string; data: any }): State {
  const d = m.data;
  switch (m.topic) {
    case "connected": return { ...s, connected: d };
    case "snapshot": return { ...s, ...d, locations: {}, telemetry: {}, ghosts: {} };
    case "f1.drivers": return { ...s, drivers: { ...s.drivers, [d.driver_number]: d } };
    case "f1.insights": return { ...s, insights: { ...s.insights, [d.driver_number]: d } };
    case "f1.commentary": return { ...s, commentary: last(s.commentary, d, 40) };
    case "f1.race_control": return { ...s, raceControl: last(s.raceControl, d, 20) };
    case "f1.weather": return { ...s, weather: d };
    case "f1.location": return { ...s, locations: byDriver(d, s.locations) };
    case "f1.telemetry": return { ...s, telemetry: byDriver(d, s.telemetry) };
    case "f1.audio": return { ...s, audio: d };
    case "ghost": return { ...s, ghosts: byDriver(d) }; // replaces: drivers without a ghost (pit, SC) disappear
  }
  return s;
}

/**
 * Opens a single WebSocket to the gateway, reconnecting every 2 s when it drops.
 * @returns the live race state
 */
export function useLive() {
  const [state, dispatch] = useReducer(reducer, initial);
  useEffect(() => {
    let ws: WebSocket, retry: ReturnType<typeof setTimeout>, closed = false;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => dispatch({ topic: "connected", data: true });
      ws.onmessage = (e) => dispatch(JSON.parse(e.data));
      ws.onclose = () => { dispatch({ topic: "connected", data: false }); if (!closed) retry = setTimeout(connect, 2000); };
    };
    connect();
    return () => { closed = true; clearTimeout(retry); ws.close(); };
  }, []);
  return state;
}

/** Formats a lap time in seconds as `m:ss.sss` ("–" when missing). */
export const fmtLap = (t: number | null | undefined) => (t ? `${Math.floor(t / 60)}:${(t % 60).toFixed(3).padStart(6, "0")}` : "–");
/** Formats a gap to the leader as `+s.sss` ("LEADER" for 0, "–" when missing). */
export const fmtGap = (g: number | null | undefined) => (g == null ? "–" : g === 0 ? "LEADER" : `+${g.toFixed(3)}`);

type Corner = { number: number; x: number; y: number; angle: number; name?: string };
/** Circuit scene produced by the `geo` service. */
export type Scene = {
  circuit: {
    name: string; key: number; rotation: number; outline: number[][]; corners: Corner[];
    pitLoss: { normal: number; sc: number; vsc: number }; lapMeters: number; raceLaps: number;
  };
  geo?: {
    lat: number; lon: number; scale: number; // meters per F1 unit
    east: number[]; north: number[]; // geographic directions in F1 coordinates
    terrain: { minX: number; minY: number; maxX: number; maxY: number; cols: number; rows: number; heights: number[]; uvs: number[] };
    elev: number; // terrain height exaggeration, shared with the server-built geometry
    satellite?: string; satelliteLow?: string; // versioned texture URLs (full / 2048 px)
    buildingsUrl: string; // GLB with all buildings, extruded on the server
    trees: number[][]; // [x, y, scale, hue, lightness], sampled on the server
    water: number[][][];
    attribution: string;
  };
};

/**
 * Loads the circuit scene from `/api/scene`, retrying every 10 s (geo may still be building it).
 * @returns the scene, or null until available (the UI has a fallback)
 */
export function useScene() {
  const [scene, setScene] = useState<Scene | null>(null);
  useEffect(() => {
    let stop = false;
    const load = () => fetch("/api/scene").then((r) => (r.ok ? r.json() : Promise.reject())).then((s) => !stop && setScene(s))
      .catch(() => !stop && setTimeout(load, 10_000));
    load();
    return () => { stop = true; };
  }, []);
  return scene;
}
