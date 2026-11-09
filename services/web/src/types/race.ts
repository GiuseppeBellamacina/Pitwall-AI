// Shapes of the live race data sent by the gateway.

export type Insight = {
  driver_number: number;
  pos: number;
  gap: number | null;
  gap_laps?: number | null; // laps behind the leader, when the car is lapped (no gap in seconds then)
  interval: number | null;
  lap: number;
  compound: string;
  tyre_age: number;
  deg: number | null;
  pace: number | null;
  pit_prob: number;
  undercut: boolean;
  last: number | null;
  best: number | null;
  pits: number;
};

export type Driver = {
  driver_number: number;
  name_acronym: string;
  full_name: string;
  last_name?: string;
  team_name: string;
  team_colour: string;
};

export type Commentary = { date: string; text: string; source: "llm" | "template" };

export type Loc = { driver_number: number; x: number; y: number; z?: number; date?: string };

export type Telemetry = { driver_number: number; speed: number; rpm: number; n_gear: number; throttle: number; brake: number; drs: number };

export type Ghost = { driver_number: number; x: number; y: number; delta: number };

export type Weather = {
  date?: string;
  air_temperature: number;
  track_temperature: number;
  humidity?: number;
  wind_speed?: number;
  rainfall: number;
};

/** Race description from the replayer: place, UTC lights-out time, GMT offset, laps, weather at the start. */
export type RaceCard = {
  session_key: number;
  meeting_name?: string;
  official_name?: string;
  circuit?: string;
  location?: string;
  country?: string;
  date_start: string;
  gmt_offset?: string;
  laps?: number;
  year?: number;
  weather?: Weather | null;
};

export type ResultRow = {
  position: number;
  driver_number: number;
  name?: string;
  last_name?: string;
  acronym?: string;
  team?: string;
  colour?: string;
};

/** Race lifecycle from the gateway, timers on the local clock; `seenAt` = when the phase was first seen. */
export type Lifecycle = {
  session: number | null;
  phase: "idle" | "prestart" | "racing" | "finished";
  card?: RaceCard;
  startAt?: number;
  speed?: number; // replay speed x1..x5
  nextAt?: number;
  next?: RaceCard;
  seenAt: number;
  results?: { classification: ResultRow[]; fastest_lap: { driver_number: number; acronym?: string; time: number } | null };
};
