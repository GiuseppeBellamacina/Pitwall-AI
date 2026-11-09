// The numbers behind the sounds, as pure functions (the Web Audio nodes only apply them).

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
export const clamp01 = (v: number) => clamp(v, 0, 1);

/** Engine rpm when the telemetry has none (the car is in the pit lane or the data is missing): idle plus a share of the speed. */
export const rpmFromSpeed = (speed: number) => 4200 + clamp(speed, 0, 340) * 28;

/** Tyre squeal: only while braking, and louder the faster the car is. */
export const brakeSqueal = (brake: number, speed: number) => (brake > 0 ? clamp01((speed - 60) / 200) : 0);

/** Wind noise grows with the square of the speed. */
export const windLevel = (speed: number) => clamp01(speed / 330) ** 2;

/** Loudness of a car at distance `d` metres from the listener: inverse-distance with a hard fade-out at `max`. */
export const distanceGain = (d: number, ref = 40, max = 700) => (d >= max ? 0 : (ref / (ref + d)) ** 1.3 * (1 - d / max));

/** Pitch factor for a source moving at `closing` m/s relative to the listener (negative = approaching): the Doppler effect. */
export const doppler = (closing: number) => 343 / (343 + clamp(closing, -120, 120));

/** Stereo position (-1 left .. 1 right) of a source at (relX, relZ) metres from a listener whose right-hand direction is (rx, rz). */
export function pan(relX: number, relZ: number, rx: number, rz: number) {
  const d = Math.hypot(relX, relZ);
  return d < 1 ? 0 : clamp((relX * rx + relZ * rz) / d, -1, 1);
}

/** The `n` cars nearest to the listener. Cars that already have a voice keep it while they are among the nearest `n + 2`: no pitch jumps when two swap places. */
export function nearest(cars: { id: number; x: number; z: number }[], lx: number, lz: number, n: number, sticky: number[]): number[] {
  const ranked = cars.map((c) => ({ id: c.id, d: Math.hypot(c.x - lx, c.z - lz) })).sort((a, b) => a.d - b.d);
  const near = new Set(ranked.slice(0, n + 2).map((c) => c.id));
  const keep = sticky.filter((id) => near.has(id)).slice(0, n);
  for (const c of ranked) if (keep.length < n && !keep.includes(c.id)) keep.push(c.id);
  return keep;
}
