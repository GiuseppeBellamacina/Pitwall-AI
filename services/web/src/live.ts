import { useEffect, useReducer } from "react";

export type Insight = {
  driver_number: number; pos: number; gap: number | null; interval: number | null; lap: number; compound: string;
  tyre_age: number; deg: number | null; pace: number | null; pit_prob: number; undercut: boolean;
  last: number | null; best: number | null; pits: number;
};
export type Driver = { driver_number: number; name_acronym: string; full_name: string; team_name: string; team_colour: string };
export type Commentary = { date: string; text: string; source: "llm" | "template" };
export type Loc = { driver_number: number; x: number; y: number; z?: number };

export type State = {
  connected: boolean;
  drivers: Record<number, Driver>;
  insights: Record<number, Insight>;
  commentary: Commentary[];
  raceControl: { date: string; message: string }[];
  weather: { air_temperature: number; track_temperature: number; rainfall: number } | null;
  track: number[][]; // [x, y, z]
  locations: Record<number, Loc>;
  events: any[];
};

const initial: State = { connected: false, drivers: {}, insights: {}, commentary: [], raceControl: [], weather: null, track: [], locations: {}, events: [] };
const last = <T,>(arr: T[], v: T, n: number) => [...arr, v].slice(-n);

function reducer(s: State, m: { topic: string; data: any }): State {
  const d = m.data;
  switch (m.topic) {
    case "connected": return { ...s, connected: d };
    case "snapshot": return { ...s, ...d, locations: {} };
    case "f1.drivers": return { ...s, drivers: { ...s.drivers, [d.driver_number]: d } };
    case "f1.insights": return { ...s, insights: { ...s.insights, [d.driver_number]: d } };
    case "f1.commentary": return { ...s, commentary: last(s.commentary, d, 40) };
    case "f1.race_control": return { ...s, raceControl: last(s.raceControl, d, 20) };
    case "f1.weather": return { ...s, weather: d };
    case "f1.events": return { ...s, events: last(s.events, d, 30) };
    case "f1.location": {
      const locations = { ...s.locations };
      for (const l of d) locations[l.driver_number] = l;
      return { ...s, locations };
    }
  }
  return s;
}

/** Un solo WebSocket verso il gateway, con riconnessione automatica. */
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

export const fmtLap = (t: number | null | undefined) => (t ? `${Math.floor(t / 60)}:${(t % 60).toFixed(3).padStart(6, "0")}` : "–");
export const fmtGap = (g: number | null | undefined) => (g == null ? "–" : g === 0 ? "LEADER" : `+${g.toFixed(3)}`);
