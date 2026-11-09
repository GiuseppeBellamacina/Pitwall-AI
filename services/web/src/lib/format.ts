// Display formats for lap times and gaps.

/** Formats a lap time in seconds as `m:ss.sss` ("–" when missing). */
export const fmtLap = (t: number | null | undefined) => (t ? `${Math.floor(t / 60)}:${(t % 60).toFixed(3).padStart(6, "0")}` : "–");

/** Formats a gap to the leader as `+s.sss` ("LEADER" for 0), `+N G` for a lapped car, "–" when missing. */
export const fmtGap = (g: number | null | undefined, laps?: number | null) =>
  g == null ? (laps ? `+${laps} G` : "–") : g === 0 ? "LEADER" : `+${g.toFixed(3)}`;
