// Volumes the user can set (0..1 each), kept in the browser. The sound engine and the voice player listen to changes.
export type VolumeKey = "master" | "engines" | "effects" | "signals" | "voice";

export const VOLUME_LABELS: Record<VolumeKey, string> = {
  master: "Generale",
  engines: "Motori",
  effects: "Gomme, freni e vento",
  signals: "Semaforo e bandiera",
  voice: "Telecronaca",
};

const DEFAULTS: Record<VolumeKey, number> = { master: 1, engines: 0.6, effects: 0.6, signals: 0.6, voice: 1 };
const STORE = "pitwall.volumes.v2";

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) ?? "{}");
    const v = { ...DEFAULTS };
    for (const k of Object.keys(v) as VolumeKey[]) if (typeof saved[k] === "number") v[k] = Math.min(1, Math.max(0, saved[k]));
    return v;
  } catch {
    return { ...DEFAULTS }; // storage blocked or corrupted: the defaults
  }
}

export const volumes = load();

/** Level of the commentary voice: its own volume times the general one. */
export const voiceLevel = () => volumes.voice * volumes.master;
const listeners = new Set<() => void>();

export function setVolume(key: VolumeKey, value: number) {
  volumes[key] = Math.min(1, Math.max(0, value));
  try {
    localStorage.setItem(STORE, JSON.stringify(volumes));
  } catch {}
  for (const l of listeners) l();
}

export function onVolumes(fn: () => void) {
  listeners.add(fn);
  return () => void listeners.delete(fn);
}
