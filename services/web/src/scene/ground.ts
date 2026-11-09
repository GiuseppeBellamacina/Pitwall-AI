// Ground height (terrain blended with the level road), slope tilt for cars and F1 -> world conversion.

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { TRACK_W } from "./constants";

/** Scale (meters per F1 unit) and terrain height sampler in F1 coordinates. */
export type Ground = { S: number; height: (x: number, y: number) => number };

const ROAD_SIGMA = 45; // metres: attenuates anything shorter than ~100 m by more than 50x, keeps real slopes

/** Gaussian low-pass of `values` (one per outline point) along the closed outline; `sigma` in metres, `S` metres per F1 unit. */
export function smoothAlong(values: number[], outline: number[][], S: number, sigma: number): number[] {
  const n = values.length;
  const gap = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1]) * S;
  const at = [0]; // distance along the outline of each point
  for (let i = 1; i < n; i++) at.push(at[i - 1] + gap(outline[i - 1], outline[i]));
  const length = at[n - 1] + gap(outline[n - 1], outline[0]);
  return values.map((_, i) => {
    let sum = 0,
      weights = 0;
    for (let k = 0; k < n; k++) {
      const d0 = Math.abs(at[k] - at[i]),
        d = Math.min(d0, length - d0); // the circuit is a loop
      if (d > 3 * sigma) continue;
      const w = Math.exp(-(d * d) / (2 * sigma * sigma));
      sum += w * values[k];
      weights += w;
    }
    return sum / weights;
  });
}

/** Terrain height (m) at an F1 point; near the track it is blended to a level road profile, since the ~25 m terrain cells would tilt the road across its width. */
export function ground(scene: Scene | null): Ground {
  const S = scene?.geo?.scale ?? 0.1;
  const t = scene?.geo?.terrain;
  const elev = scene?.geo?.elev ?? 2; // exaggeration chosen by the server, same as buildings.glb
  if (!t) return { S, height: () => 0 };
  const base = (x: number, y: number) => {
    const fx = Math.min(Math.max((x - t.minX) / (t.maxX - t.minX), 0), 1) * (t.cols - 1);
    const fy = Math.min(Math.max((y - t.minY) / (t.maxY - t.minY), 0), 1) * (t.rows - 1);
    const i = Math.min(Math.floor(fx), t.cols - 2),
      j = Math.min(Math.floor(fy), t.rows - 2);
    const u = fx - i,
      v = fy - j,
      h = (a: number, b: number) => t.heights[b * t.cols + a];
    // interpolate on the rendered triangles (k,k+1,k+cols) / (k+1,k+cols+1,k+cols), same as geo's height_at, so things sit on the surface
    const h00 = h(i, j),
      h10 = h(i + 1, j),
      h01 = h(i, j + 1),
      h11 = h(i + 1, j + 1);
    return (u + v <= 1 ? h00 + u * (h10 - h00) + v * (h01 - h00) : h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11)) * elev;
  };
  const o = scene!.circuit.outline,
    n = o.length;
  if (n < 3) return { S, height: base };
  // road profile: terrain height under the centre line, low-passed along the track. The elevation data is whole metres sampled every
  // ~40 m, so the raw profile climbs in steps; a box average does not remove them, a Gaussian does (the cars would climb stairs).
  const road = smoothAlong(
    o.map(([x, y]) => base(x, y)),
    o,
    S,
    ROAD_SIGMA,
  );
  const CELL = 40 / S; // spatial buckets of 40 m, in F1 units
  const buckets = new Map<string, number[]>();
  o.forEach(([x, y], i) => {
    const key = `${Math.floor(x / CELL)},${Math.floor(y / CELL)}`;
    (buckets.get(key) ?? buckets.set(key, []).get(key)!).push(i);
  });
  const CORE = (TRACK_W / 2 + 3) / S,
    FADE = 25 / S; // F1 units: fully flat out to CORE, then blended out to CORE + FADE
  return {
    S,
    height(x, y) {
      const cx = Math.floor(x / CELL),
        cy = Math.floor(y / CELL);
      let k = -1,
        bd = Infinity;
      for (let dx = -1; dx <= 1; dx++)
        for (let dy = -1; dy <= 1; dy++)
          for (const i of buckets.get(`${cx + dx},${cy + dy}`) ?? []) {
            const d = (o[i][0] - x) ** 2 + (o[i][1] - y) ** 2;
            if (d < bd) {
              bd = d;
              k = i;
            }
          }
      const ground = base(x, y);
      if (k < 0) return ground;
      // distance to, and height at, the nearest point of the polyline (projection on the two segments around k)
      let dist = Math.sqrt(bd),
        hr = road[k];
      for (const j of [(k + 1) % n, (k - 1 + n) % n]) {
        const ax = o[k][0],
          ay = o[k][1],
          ex = o[j][0] - ax,
          ey = o[j][1] - ay,
          len2 = ex * ex + ey * ey;
        if (len2 < 1e-9) continue;
        const f = Math.min(Math.max(((x - ax) * ex + (y - ay) * ey) / len2, 0), 1);
        const d = Math.hypot(x - (ax + f * ex), y - (ay + f * ey));
        if (d < dist) {
          dist = d;
          hr = road[k] + f * (road[j] - road[k]);
        }
      }
      const w = dist <= CORE ? 1 : dist >= CORE + FADE ? 0 : (1 - (dist - CORE) / FADE) ** 2 * (3 - 2 * (1 - (dist - CORE) / FADE));
      return ground + (hr - ground) * w;
    },
  };
}

/** Pitch/roll `obj` to the slope under it, smoothed by `a` (0..1); state in `userData.tilt` (radians, +p = nose up). Yaw is the caller's. */
export function tilt(obj: THREE.Object3D, g: Ground, a: number) {
  const h = obj.rotation.y,
    { x, z } = obj.position,
    L = 3,
    W = 1.5; // half wheelbase / half track, meters
  const [fx, fz, sx, sz] = [Math.sin(h), Math.cos(h), Math.cos(h), -Math.sin(h)];
  const H = (dx: number, dz: number) => g.height((x + dx) / g.S, -(z + dz) / g.S);
  const clamp = (v: number) => Math.max(-0.5, Math.min(0.5, v));
  const pitch = clamp(Math.atan2(H(fx * L, fz * L) - H(-fx * L, -fz * L), 2 * L));
  const roll = clamp(Math.atan2(H(sx * W, sz * W) - H(-sx * W, -sz * W), 2 * W));
  obj.userData.tilt ??= { p: 0, r: 0 };
  const t = obj.userData.tilt;
  t.p += (pitch - t.p) * a;
  t.r += (roll - t.r) * a;
  obj.rotation.order = "YXZ"; // yaw first, then pitch/roll in the car's own frame
  obj.rotation.x = -t.p;
  obj.rotation.z = t.r;
}

/** F1 point -> three.js position on the ground, lifted by `lift` m. */
export const onGround = (g: Ground, x: number, y: number, lift = 0) => new THREE.Vector3(x * g.S, g.height(x, y) + lift, -y * g.S);
