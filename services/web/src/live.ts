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
export type Weather = { date?: string; air_temperature: number; track_temperature: number; humidity?: number; wind_speed?: number; rainfall: number };
/** Race description from the replayer: place, UTC lights-out time, GMT offset, laps, weather at the start. */
export type RaceCard = {
  session_key: number; meeting_name?: string; official_name?: string; circuit?: string; location?: string; country?: string;
  date_start: string; gmt_offset?: string; laps?: number; year?: number; weather?: Weather | null;
};
export type ResultRow = { position: number; driver_number: number; name?: string; last_name?: string; acronym?: string; team?: string; colour?: string };
/**
 * Race lifecycle from the gateway. Timers are converted to the local clock on arrival
 * (`seenAt` = local time the current phase was first seen).
 */
export type Lifecycle = {
  session: number | null; phase: "idle" | "prestart" | "racing" | "finished"; card?: RaceCard;
  startAt?: number; nextAt?: number; next?: RaceCard; seenAt: number;
  results?: { classification: ResultRow[]; fastest_lap: { driver_number: number; acronym?: string; time: number } | null };
};

/** Live race state, built from the gateway snapshot and WebSocket updates. */
type State = {
  connected: boolean;
  drivers: Record<number, Driver>;
  insights: Record<number, Insight>;
  commentary: Commentary[];
  raceControl: { date: string; message: string }[];
  weather: Weather | null;
  track: number[][]; // [x, y, z]
  locations: Record<number, Loc>;
  telemetry: Record<number, Telemetry>;
  ghosts: Record<number, Ghost>;
  audio: { url: string; text: string } | null;
  lifecycle: Lifecycle;
};

const initial: State = { connected: false, drivers: {}, insights: {}, commentary: [], raceControl: [], weather: null, track: [], locations: {}, telemetry: {}, ghosts: {}, audio: null, lifecycle: { session: null, phase: "idle", seenAt: 0 } };
/** Merges rows into a record keyed by driver number (on top of `prev`). */
const byDriver = <T extends { driver_number: number }>(rows: T[], prev: Record<number, T> = {}) => {
  const out = { ...prev };
  for (const r of rows) out[r.driver_number] = r;
  return out;
};
/** Appends `v` and keeps only the last `n` items. */
const last = <T,>(arr: T[], v: T, n: number) => [...arr, v].slice(-n);

/** Converts the gateway's lifecycle (server clock, `serverNow`) to the local clock. */
function localLife(l: any, prev: Lifecycle): Lifecycle {
  const skew = Date.now() - l.serverNow;
  const same = l.phase === prev.phase && l.session === prev.session;
  // first snapshot after opening the page: the phase began earlier, so no start/finish animation
  const seenAt = same ? prev.seenAt : prev.session == null ? 0 : Date.now();
  return { ...l, startAt: l.startAt && l.startAt + skew, nextAt: l.nextAt && l.nextAt + skew, seenAt };
}

/** Applies one gateway message (`{ topic, data }`) to the live state. */
function reducer(s: State, m: { topic: string; data: any }): State {
  const d = m.data;
  switch (m.topic) {
    case "connected": return { ...s, connected: d };
    // a snapshot replaces everything: it is also broadcast when a new race starts
    case "snapshot": return { ...initial, connected: s.connected, audio: s.audio, ...d, lifecycle: localLife(d.lifecycle, s.lifecycle) };
    case "lifecycle": return { ...s, lifecycle: localLife(d, s.lifecycle) };
    case "track": return { ...s, track: d };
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

/** Connection status shown by the loading/error screens. */
export type Link = {
  everConnected: boolean; // false until the first successful handshake (full-screen loading/error)
  failures: number;       // consecutive failed attempts
  retryAt: number | null; // epoch ms of the next automatic attempt
};

/**
 * Opens a single WebSocket to the gateway and reconnects with exponential backoff (1 s up to 15 s).
 * @returns the live race state, the connection status and `retryNow` to skip the wait
 */
export function useLive() {
  const [state, dispatch] = useReducer(reducer, initial);
  const [link, setLink] = useState<Link>({ everConnected: false, failures: 0, retryAt: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let closed = false, failures = 0, retry: ReturnType<typeof setTimeout> | undefined;
    let ws: WebSocket;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => {
        failures = 0;
        dispatch({ topic: "connected", data: true });
        setLink({ everConnected: true, failures: 0, retryAt: null });
      };
      ws.onmessage = (e) => dispatch(JSON.parse(e.data));
      ws.onclose = () => {
        dispatch({ topic: "connected", data: false });
        if (closed) return;
        const wait = Math.min(15_000, 1000 * 2 ** failures++);
        setLink((l) => ({ ...l, failures, retryAt: Date.now() + wait }));
        retry = setTimeout(connect, wait);
      };
    };
    connect();
    return () => { closed = true; clearTimeout(retry); ws.close(); };
  }, [attempt]);
  /** Abandons the current wait and reconnects immediately. */
  const retryNow = () => { setLink((l) => ({ ...l, retryAt: null })); setAttempt((a) => a + 1); };
  return { ...state, link, retryNow };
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

/** Scene availability: `building` = geo is still creating it (503), `unavailable` = no geodata for this circuit. */
export type SceneStatus = "loading" | "building" | "ready" | "unavailable";

/**
 * Loads the circuit scene of the current race from `/api/scene` (again when the race changes). While geo is building it (HTTP 503) or the gateway is
 * unreachable it retries every 10 s; a 404 means the scene could not be built and the UI keeps
 * its simplified map.
 * @returns the scene (null until available) and its status
 */
export function useScene(session: number | null) {
  const [scene, setScene] = useState<Scene | null>(null);
  const [status, setStatus] = useState<SceneStatus>("loading");
  useEffect(() => {
    let stop = false, retry: ReturnType<typeof setTimeout> | undefined;
    setScene(null);
    setStatus("loading");
    const load = async () => {
      try {
        const r = await fetch(`/api/scene${session != null ? `?session=${session}` : ""}`);
        if (stop) return;
        if (r.ok) { setScene(await r.json()); setStatus("ready"); return; }
        if (r.status === 404) { setStatus("unavailable"); return; }
        setStatus("building");
      } catch { /* gateway unreachable: the connection screens already say so */ }
      if (!stop) retry = setTimeout(load, 10_000);
    };
    load();
    return () => { stop = true; clearTimeout(retry); };
  }, [session]);
  return { scene, status };
}
