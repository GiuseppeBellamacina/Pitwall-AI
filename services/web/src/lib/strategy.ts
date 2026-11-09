// Client-side strategy maths: pure functions over the insights computed by Spark.
import { CAR } from "../scene/car";
import type { Insight } from "../types/race";

type Ins = Record<number, Insight>;
const ranked = (ins: Ins) =>
  Object.values(ins)
    .filter((i) => i.pos)
    .sort((a, b) => a.pos - b.pos);

export type Battle = { attacker: number; defender: number; interval: number };

/** Pairs in DRS range: cars within `limit` seconds of the car directly ahead. */
export function findBattles(ins: Ins, limit = 1.0): Battle[] {
  const byPos = new Map(ranked(ins).map((i) => [i.pos, i]));
  return ranked(ins)
    .filter((i) => i.pos > 1 && i.interval != null && i.interval > 0 && i.interval < limit && byPos.has(i.pos - 1))
    .map((i) => ({ attacker: i.driver_number, defender: byPos.get(i.pos - 1)!.driver_number, interval: i.interval! }));
}

export type PitSimResult = {
  pos: number;
  lost: number;
  gap: number;
  ahead?: number;
  gapAhead?: number;
  behind?: number;
  gapBehind?: number;
};

/** "Pit now?": where the driver would rejoin if they stopped now. */
export function pitSim(ins: Ins, n: number, pitLoss: number): PitSimResult | null {
  const me = ins[n];
  if (!me?.pos || me.gap == null) return null;
  const gap = me.gap + pitLoss;
  const others = ranked(ins).filter((i) => i.driver_number !== n && i.gap != null);
  const before = others.filter((i) => i.gap! < gap);
  const after = others.filter((i) => i.gap! >= gap);
  const ahead = before.at(-1),
    behind = after[0];
  const pos = before.length + 1;
  return {
    pos,
    lost: pos - me.pos,
    gap,
    ahead: ahead?.driver_number,
    gapAhead: ahead && +(gap - ahead.gap!).toFixed(1),
    behind: behind?.driver_number,
    gapBehind: behind && +(behind.gap! - gap).toFixed(1),
  };
}

type Prediction = { driver_number: number; pos: number; delta: number; projGap: number | null };

/**
 * Predicted order: gap + pace delta over the remaining laps + degradation + one stop if not pitted yet (two-compound rule).
 * ponytail: linear model, ignores safety cars and traffic; degradation is capped at 3 s.
 */
export function predictedOrder(ins: Ins, raceLaps: number, pitLoss: number): Prediction[] {
  const rows = ranked(ins);
  const leaderPace = rows[0]?.pace ?? null;
  const proj = rows.map((i) => {
    if (i.gap == null || leaderPace == null) return { i, projGap: null };
    const left = Math.max(0, raceLaps - (i.lap ?? 0));
    const pace = (i.pace ?? leaderPace) - leaderPace;
    const deg = Math.min(3, (Math.max(0, i.deg ?? 0) * left * left) / 2);
    const stop = (i.pits ?? 0) === 0 && left > 2 ? pitLoss : 0;
    return { i, projGap: i.gap + pace * left + deg + stop };
  });
  const known = proj.filter((p) => p.projGap != null).sort((a, b) => a.projGap! - b.projGap!);
  const lapped = proj.filter((p) => p.projGap == null);
  return [...known, ...lapped].map((p, k) => ({
    driver_number: p.i.driver_number,
    pos: k + 1,
    delta: p.i.pos - (k + 1),
    projGap: p.projGap,
  }));
}

/** Drivers whose position never arrived (a leader whose only position row dates from before the race) get one from the gaps:
 * the free places, handed out by gap to the leader. Everybody else keeps what the server sent. */
export function fillPositions(ins: Record<number, Insight>): Record<number, Insight> {
  const all = Object.values(ins);
  const missing = all.filter((i) => !i.pos);
  if (!missing.length) return ins;
  const taken = new Set(all.filter((i) => i.pos).map((i) => i.pos));
  const free = Array.from({ length: all.length }, (_, k) => k + 1).filter((p) => !taken.has(p));
  const out = { ...ins };
  missing
    .sort((a, b) => (a.gap ?? Number.POSITIVE_INFINITY) - (b.gap ?? Number.POSITIVE_INFINITY))
    .forEach((i, k) => {
      if (free[k] != null) out[i.driver_number] = { ...i, pos: free[k] };
    });
  return out;
}

/** true between a red flag and the restart (the race is suspended, cars in the pit lane). */
export function redFlag(rc: { message: string }[]) {
  for (const { message: m } of [...rc].reverse()) {
    if (m === "RED FLAG") return true;
    if (m === "SESSION STARTED" || m === "SESSION RESUMED") return false;
  }
  return false;
}

/** Current neutralization state from the latest race control messages (it changes the pit loss). */
export function neutralization(rc: { message: string }[]): "sc" | "vsc" | null {
  for (const { message: m } of [...rc].reverse()) {
    if (m.includes("VIRTUAL SAFETY CAR DEPLOYED")) return "vsc";
    if (m.includes("SAFETY CAR DEPLOYED")) return "sc";
    if (m.includes("ENDING") || m.includes("IN THIS LAP") || m.includes("GREEN")) return null;
  }
  return null;
}
