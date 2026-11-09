// Live race state: one WebSocket to the gateway, reconnecting with backoff, reduced into a single state object.

import { useEffect, useReducer, useState } from "react";
import { ghostMotion, motion } from "../lib/motion";
import { fillPositions } from "../lib/strategy";
import type { Commentary, Driver, Ghost, Insight, Lifecycle, Loc, Telemetry, Weather } from "../types/race";

/** A ghost point as a motion sample: `t` is the race time (ms) of the car sample it was computed for. */
const ghostSample = (g: { driver_number: number; t: number; x: number; y: number }) => ({
  driver_number: g.driver_number,
  date: new Date(g.t).toISOString(),
  x: g.x,
  y: g.y,
});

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

const initial: State = {
  connected: false,
  drivers: {},
  insights: {},
  commentary: [],
  raceControl: [],
  weather: null,
  track: [],
  locations: {},
  telemetry: {},
  ghosts: {},
  audio: null,
  lifecycle: { session: null, phase: "idle", seenAt: 0 },
};

const byDriver = <T extends { driver_number: number }>(rows: T[], prev: Record<number, T> = {}) => {
  const out = { ...prev };
  for (const r of rows) out[r.driver_number] = r;
  return out;
};

const keepLast = <T>(arr: T[], v: T, n: number) => [...arr, v].slice(-n);

/** Converts the gateway's lifecycle (server clock, `serverNow`) to the local clock. */
function localLife(l: any, prev: Lifecycle): Lifecycle {
  const skew = Date.now() - l.serverNow;
  const same = l.phase === prev.phase && l.session === prev.session;
  // first snapshot after opening the page: the phase began earlier, so no start/finish animation
  const seenAt = same ? prev.seenAt : prev.session == null ? 0 : Date.now();
  return { ...l, startAt: l.startAt && l.startAt + skew, nextAt: l.nextAt && l.nextAt + skew, seenAt };
}

function reducer(s: State, m: { topic: string; data: any }): State {
  const d = m.data;
  switch (m.topic) {
    case "connected":
      return { ...s, connected: d };
    // a snapshot replaces everything: it is also broadcast when a new race starts
    case "snapshot":
      return {
        ...initial,
        connected: s.connected,
        audio: s.audio,
        ...d,
        insights: fillPositions(d.insights ?? {}),
        lifecycle: localLife(d.lifecycle, s.lifecycle),
      };
    case "lifecycle":
      return { ...s, lifecycle: localLife(d, s.lifecycle) };
    case "track":
      return { ...s, track: d };
    case "f1.drivers":
      return { ...s, drivers: { ...s.drivers, [d.driver_number]: d } };
    case "f1.insights":
      return { ...s, insights: fillPositions({ ...s.insights, [d.driver_number]: d }) };
    case "f1.commentary":
      return { ...s, commentary: keepLast(s.commentary, d, 40) };
    case "f1.race_control":
      return { ...s, raceControl: keepLast(s.raceControl, d, 20) };
    case "f1.weather":
      return { ...s, weather: d };
    case "f1.location":
      return { ...s, locations: byDriver(d, s.locations) };
    case "f1.telemetry":
      return { ...s, telemetry: byDriver(d, s.telemetry) };
    case "f1.audio":
      return { ...s, audio: d };
    case "ghost":
      return { ...s, ghosts: byDriver(d) }; // replaces: drivers without a ghost (pit, SC) disappear
  }
  return s;
}

export type Link = {
  everConnected: boolean; // false until the first successful handshake (full-screen loading/error)
  failures: number; // consecutive failed attempts
  retryAt: number | null; // epoch ms of the next automatic attempt
};

/** Single WebSocket to the gateway, reconnecting with backoff (1-15 s). */
export function useLive() {
  const [state, dispatch] = useReducer(reducer, initial);
  const [link, setLink] = useState<Link>({ everConnected: false, failures: 0, retryAt: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let closed = false,
      failures = 0,
      retry: ReturnType<typeof setTimeout> | undefined;
    let ws: WebSocket;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => {
        failures = 0;
        dispatch({ topic: "connected", data: true });
        setLink({ everConnected: true, failures: 0, retryAt: null });
      };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        // the 3D view draws the cars from their recorded positions (lib/motion), not from the latest state
        if (m.topic === "f1.location") motion.push(m.data, performance.now());
        else if (m.topic === "ghost") ghostMotion.push(m.data.map(ghostSample), performance.now());
        else if (m.topic === "snapshot") {
          motion.reset(); // a new race, or the first message after connecting: start from the last known positions
          ghostMotion.reset();
          motion.push(Object.values(m.data.locations ?? {}), performance.now());
          motion.assumeStopped(m.data.retired ?? []);
        }
        dispatch(m);
      };
      ws.onclose = () => {
        dispatch({ topic: "connected", data: false });
        if (closed) return;
        const wait = Math.min(15_000, 1000 * 2 ** failures++);
        setLink((l) => ({ ...l, failures, retryAt: Date.now() + wait }));
        retry = setTimeout(connect, wait);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws.close();
    };
  }, [attempt]);
  const retryNow = () => {
    setLink((l) => ({ ...l, retryAt: null }));
    setAttempt((a) => a + 1);
  };
  return { ...state, link, retryNow };
}

/** Everything useLive returns: the race state plus the connection helpers. */
export type Live = ReturnType<typeof useLive>;
