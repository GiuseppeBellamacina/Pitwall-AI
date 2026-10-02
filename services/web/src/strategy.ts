// Calcoli di strategia lato client: funzioni pure sugli insights che arrivano da Spark.
import type { Insight } from "./live";

type Ins = Record<number, Insight>;
const ranked = (ins: Ins) => Object.values(ins).filter((i) => i.pos).sort((a, b) => a.pos - b.pos);

export type Battle = { attacker: number; defender: number; interval: number };

/** Coppie in zona DRS: chi è entro `limit` secondi dall'auto davanti. */
export function battles(ins: Ins, limit = 1.0): Battle[] {
  const byPos = new Map(ranked(ins).map((i) => [i.pos, i]));
  return ranked(ins)
    .filter((i) => i.pos > 1 && i.interval != null && i.interval > 0 && i.interval < limit && byPos.has(i.pos - 1))
    .map((i) => ({ attacker: i.driver_number, defender: byPos.get(i.pos - 1)!.driver_number, interval: i.interval! }));
}

export type PitSim = { pos: number; lost: number; gap: number; ahead?: number; gapAhead?: number; behind?: number; gapBehind?: number };

/** "Box ora?": dove rientra il pilota se si ferma adesso, dato il tempo perso in pit lane del circuito. */
export function pitSim(ins: Ins, n: number, pitLoss: number): PitSim | null {
  const me = ins[n];
  if (!me?.pos || me.gap == null) return null;
  const gap = me.gap + pitLoss;
  const others = ranked(ins).filter((i) => i.driver_number !== n && i.gap != null);
  const before = others.filter((i) => i.gap! < gap);
  const after = others.filter((i) => i.gap! >= gap);
  const ahead = before.at(-1), behind = after[0];
  const pos = before.length + 1;
  return {
    pos, lost: pos - me.pos, gap,
    ahead: ahead?.driver_number, gapAhead: ahead && +(gap - ahead.gap!).toFixed(1),
    behind: behind?.driver_number, gapBehind: behind && +(behind.gap! - gap).toFixed(1),
  };
}

export type Prediction = { driver_number: number; pos: number; delta: number; projGap: number | null };

/**
 * Ordine d'arrivo previsto: distacco attuale + differenza di passo sui giri mancanti + degrado accumulato
 * + una sosta se il pilota non si è ancora fermato (obbligo di due mescole).
 * ponytail: modello lineare, ignora safety car e traffico; il degrado è limitato a 3 s per non esplodere.
 */
export function predictedOrder(ins: Ins, raceLaps: number, pitLoss: number): Prediction[] {
  const rows = ranked(ins);
  const leaderPace = rows[0]?.pace ?? null;
  const proj = rows.map((i) => {
    if (i.gap == null || leaderPace == null) return { i, projGap: null };
    const left = Math.max(0, raceLaps - (i.lap ?? 0));
    const pace = (i.pace ?? leaderPace) - leaderPace;
    const deg = Math.min(3, Math.max(0, i.deg ?? 0) * left * left / 2);
    const stop = (i.pits ?? 0) === 0 && left > 2 ? pitLoss : 0;
    return { i, projGap: i.gap + pace * left + deg + stop };
  });
  const known = proj.filter((p) => p.projGap != null).sort((a, b) => a.projGap! - b.projGap!);
  const lapped = proj.filter((p) => p.projGap == null);
  return [...known, ...lapped].map((p, k) => ({ driver_number: p.i.driver_number, pos: k + 1, delta: p.i.pos - (k + 1), projGap: p.projGap }));
}

/** Giri di gara regolamentari: il minimo numero di giri che supera 305 km. */
export const raceLapsFor = (lapMeters: number) => Math.ceil(305_000 / lapMeters);

/** Stato neutralizzazione dagli ultimi messaggi della direzione gara: cambia il tempo perso ai box. */
export function neutralization(rc: { message: string }[]): "sc" | "vsc" | null {
  for (const { message: m } of [...rc].reverse()) {
    if (m.includes("VIRTUAL SAFETY CAR DEPLOYED")) return "vsc";
    if (m.includes("SAFETY CAR DEPLOYED")) return "sc";
    if (m.includes("ENDING") || m.includes("IN THIS LAP") || m.includes("GREEN")) return null;
  }
  return null;
}
