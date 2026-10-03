// 3D scene builders. Convention: F1 coordinates (x, y) -> three (x·S, height, -y·S), S = meters per F1 unit.
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Driver, Scene } from "./live";

export const CAR_SCALE = 2; // cars slightly larger than life, to be visible from above
const TRACK_W = 12;  // track width in meters

/** Scale (meters per F1 unit) and terrain height sampler in F1 coordinates. */
export type Ground = { S: number; height: (x: number, y: number) => number };

/**
 * Builds the ground model: terrain height (m, already exaggerated) at an F1 point by triangle
 * interpolation on the `geo` grid; flat when there is no terrain. Around the track the height is blended
 * toward the (smoothed) height profile of the road: the terrain data is coarse (~25 m cells), so without
 * this a road on a hillside would tilt across its width and cut into the slope. The road itself is level
 * across; its embankments fade into the real terrain over ~25 m.
 * @param scene circuit scene, or null
 * @returns scale and height sampler
 */
export function ground(scene: Scene | null): Ground {
  const S = scene?.geo?.scale ?? 0.1;
  const t = scene?.geo?.terrain;
  const elev = scene?.geo?.elev ?? 2; // height exaggeration decided by the server (same value used for buildings.glb)
  if (!t) return { S, height: () => 0 };
  const base = (x: number, y: number) => {
    const fx = Math.min(Math.max((x - t.minX) / (t.maxX - t.minX), 0), 1) * (t.cols - 1);
    const fy = Math.min(Math.max((y - t.minY) / (t.maxY - t.minY), 0), 1) * (t.rows - 1);
    const i = Math.min(Math.floor(fx), t.cols - 2), j = Math.min(Math.floor(fy), t.rows - 2);
    const u = fx - i, v = fy - j, h = (a: number, b: number) => t.heights[b * t.cols + a];
    // the terrain mesh splits each cell into triangles (k,k+1,k+cols) and (k+1,k+cols+1,k+cols): interpolate on those
    // (same as geo's height_at), so the track and the cars sit ON the rendered surface, not under it on slopes
    const h00 = h(i, j), h10 = h(i + 1, j), h01 = h(i, j + 1), h11 = h(i + 1, j + 1);
    return (u + v <= 1 ? h00 + u * (h10 - h00) + v * (h01 - h00) : h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11)) * elev;
  };
  const o = scene!.circuit.outline, n = o.length;
  if (n < 3) return { S, height: base };
  // road profile: terrain height under the centre line, smoothed over +-6 points (~30 m)
  const raw = o.map(([x, y]) => base(x, y));
  const road = raw.map((_, i) => { let s = 0; for (let d = -6; d <= 6; d++) s += raw[(i + d + n) % n]; return s / 13; });
  const CELL = 40 / S; // spatial buckets of 40 m, in F1 units
  const buckets = new Map<string, number[]>();
  o.forEach(([x, y], i) => {
    const key = `${Math.floor(x / CELL)},${Math.floor(y / CELL)}`;
    (buckets.get(key) ?? buckets.set(key, []).get(key)!).push(i);
  });
  const CORE = (TRACK_W / 2 + 3) / S, FADE = 25 / S; // F1 units: fully flat out to CORE, then blended out to CORE + FADE
  return {
    S,
    height(x, y) {
      const cx = Math.floor(x / CELL), cy = Math.floor(y / CELL);
      let k = -1, bd = Infinity;
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++)
        for (const i of buckets.get(`${cx + dx},${cy + dy}`) ?? []) {
          const d = (o[i][0] - x) ** 2 + (o[i][1] - y) ** 2;
          if (d < bd) { bd = d; k = i; }
        }
      const ground = base(x, y);
      if (k < 0) return ground;
      // distance to, and height at, the nearest point of the polyline (projection on the two segments around k)
      let dist = Math.sqrt(bd), hr = road[k];
      for (const j of [(k + 1) % n, (k - 1 + n) % n]) {
        const ax = o[k][0], ay = o[k][1], ex = o[j][0] - ax, ey = o[j][1] - ay, len2 = ex * ex + ey * ey;
        if (len2 < 1e-9) continue;
        const f = Math.min(Math.max(((x - ax) * ex + (y - ay) * ey) / len2, 0), 1);
        const d = Math.hypot(x - (ax + f * ex), y - (ay + f * ey));
        if (d < dist) { dist = d; hr = road[k] + f * (road[j] - road[k]); }
      }
      const w = dist <= CORE ? 1 : dist >= CORE + FADE ? 0 : (1 - (dist - CORE) / FADE) ** 2 * (3 - 2 * (1 - (dist - CORE) / FADE));
      return ground + (hr - ground) * w;
    },
  };
}

/**
 * Tilts a car (or anything heading along `rotation.y`) to the slope under it: pitch from the ground height a
 * little ahead and behind, roll from the two sides. Smoothed by `a` (0..1 per call); yaw is left to the caller.
 * Pitch/roll are kept in `obj.userData.tilt` ({ p, r }, radians, +p = nose up).
 */
export function tilt(obj: THREE.Object3D, g: Ground, a: number) {
  const h = obj.rotation.y, { x, z } = obj.position, L = 3, W = 1.5; // half wheelbase / half track, meters
  const [fx, fz, sx, sz] = [Math.sin(h), Math.cos(h), Math.cos(h), -Math.sin(h)];
  const H = (dx: number, dz: number) => g.height((x + dx) / g.S, -(z + dz) / g.S);
  const clamp = (v: number) => Math.max(-0.5, Math.min(0.5, v));
  const pitch = clamp(Math.atan2(H(fx * L, fz * L) - H(-fx * L, -fz * L), 2 * L));
  const roll = clamp(Math.atan2(H(sx * W, sz * W) - H(-sx * W, -sz * W), 2 * W));
  const t = (obj.userData.tilt ??= { p: 0, r: 0 });
  t.p += (pitch - t.p) * a;
  t.r += (roll - t.r) * a;
  obj.rotation.order = "YXZ"; // yaw first, then pitch/roll in the car's own frame
  obj.rotation.x = -t.p;
  obj.rotation.z = t.r;
}

/** Converts an F1 point to a three.js position on the ground, optionally lifted by `lift` meters. */
export const at = (g: Ground, x: number, y: number, lift = 0) => new THREE.Vector3(x * g.S, g.height(x, y) + lift, -y * g.S);

/**
 * Terrain mesh with relief and satellite texture (UVs computed by `geo` on the grid).
 * @param satellite texture URL (full or low resolution, depending on the graphics quality)
 * @returns a shadow-receiving mesh; the texture is applied once loaded
 */
export function makeTerrain(scene: Scene, g: Ground, satellite?: string, res = 320) {
  const t = scene.geo!.terrain;
  // finer than the server grid (96x96, ~25 m cells) so the road corridor carved by `ground()` is resolved;
  // UVs are interpolated from the server ones (the satellite mapping is smooth over the area)
  const pos: number[] = [], uvs: number[] = [], idx: number[] = [];
  const uvAt = (fx: number, fy: number, c: number) => {
    const i = Math.min(Math.floor(fx), t.cols - 2), j = Math.min(Math.floor(fy), t.rows - 2), u = fx - i, v = fy - j;
    const q = (a: number, b: number) => t.uvs[2 * (b * t.cols + a) + c];
    return (q(i, j) * (1 - u) + q(i + 1, j) * u) * (1 - v) + (q(i, j + 1) * (1 - u) + q(i + 1, j + 1) * u) * v;
  };
  for (let j = 0; j < res; j++)
    for (let i = 0; i < res; i++) {
      const x = t.minX + ((t.maxX - t.minX) * i) / (res - 1), y = t.minY + ((t.maxY - t.minY) * j) / (res - 1);
      const p = at(g, x, y, -0.3);
      pos.push(p.x, p.y, p.z);
      const fx = (i / (res - 1)) * (t.cols - 1), fy = (j / (res - 1)) * (t.rows - 1);
      uvs.push(uvAt(fx, fy, 0), uvAt(fx, fy, 1));
      if (i < res - 1 && j < res - 1) {
        const k = j * res + i;
        idx.push(k, k + 1, k + res, k + 1, k + res + 1, k + res); // counter-clockwise seen from above: normals point up
      }
    }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({ color: "#8a9a7a", roughness: 1 });
  if (satellite) {
    new THREE.TextureLoader().load(satellite, (tex) => {
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.anisotropy = 8;
      mat.map = tex;
      mat.color.set("#ffffff");
      mat.needsUpdate = true;
    });
  }
  const mesh = new THREE.Mesh(geo, mat);
  mesh.receiveShadow = true;
  return mesh;
}

/** Seamless noise texture: speckled asphalt (or any grain over a base color), `size` px square. */
function grainTexture(size: number, base: string, grain: number, seed = 1) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, size, size);
  let r = seed;
  const rnd = () => ((r = (r * 1664525 + 1013904223) >>> 0) / 4294967296);
  for (let i = 0; i < size * size * 0.5; i++) {
    const v = Math.floor(rnd() * 255);
    ctx.fillStyle = `rgba(${v},${v},${v},${grain})`;
    ctx.fillRect(Math.floor(rnd() * size), Math.floor(rnd() * size), 1 + (rnd() > 0.9 ? 1 : 0), 1);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  return tex;
}

/**
 * Points every `step` meters along the closed outline, with the horizontal direction and the side vector.
 * @returns ground positions and frames
 */
function walk(outline: number[][], g: Ground, step: number) {
  const out: { p: THREE.Vector3; dir: THREE.Vector3; side: THREE.Vector3 }[] = [];
  const up = new THREE.Vector3(0, 1, 0);
  let next = 0; // distance (m) to the next sample inside the current segment
  for (let i = 0; i < outline.length; i++) {
    const [x0, y0] = outline[i], [x1, y1] = outline[(i + 1) % outline.length];
    const a = at(g, x0, y0), b = at(g, x1, y1);
    const dir = b.clone().sub(a).setY(0);
    const len = dir.length();
    if (len < 1e-6) continue;
    dir.divideScalar(len);
    const side = dir.clone().cross(up).normalize();
    for (; next < len; next += step) {
      const p = a.clone().addScaledVector(dir, next);
      out.push({ p: p.setY(g.height(p.x / g.S, -p.z / g.S)), dir, side });
    }
    next -= len;
  }
  return out;
}

/**
 * Asphalt ribbon along a closed polyline, with white edge lines. The cross-section is level; `ground()`
 * shapes the terrain around the road to it, so nothing dips under the ground.
 * @param outline circuit outline in F1 coordinates
 * @param g ground model
 * @param high high graphics preset: bigger asphalt texture
 */
export function makeTrack(outline: number[][], g: Ground, high = true) {
  const pts = [...outline, outline[0]].map(([x, y]) => at(g, x, y));
  const pos: number[] = [], uvs: number[] = [], idx: number[] = [], edgeL: THREE.Vector3[] = [], edgeR: THREE.Vector3[] = [];
  const up = new THREE.Vector3(0, 1, 0);
  let dist = 0;
  pts.forEach((p, i) => {
    if (i) dist += p.distanceTo(pts[i - 1]);
    const t = pts[Math.min(i + 1, pts.length - 1)].clone().sub(pts[Math.max(i - 1, 0)]).setY(0).normalize();
    const side = t.clone().cross(up).normalize().multiplyScalar(TRACK_W / 2);
    // level across: both edges at the road height (the ground around the track is shaped to it by `ground()`)
    const l = p.clone().add(side).setY(p.y + 0.3), r = p.clone().sub(side).setY(p.y + 0.3);
    pos.push(l.x, l.y, l.z, r.x, r.y, r.z);
    uvs.push(0, dist / 10, 1, dist / 10);
    edgeL.push(l.clone().setY(l.y + 0.05));
    edgeR.push(r.clone().setY(r.y + 0.05));
    if (i) idx.push(2 * i - 2, 2 * i - 1, 2 * i, 2 * i - 1, 2 * i + 1, 2 * i);
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  const group = new THREE.Group();
  // DoubleSide: triangle winding depends on the circuit's driving direction
  const asphalt = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({
    map: grainTexture(high ? 256 : 64, "#3b3f45", 0.35), roughness: 0.95, side: THREE.DoubleSide,
    polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4,
  }));
  asphalt.receiveShadow = true;
  group.add(asphalt);
  const white = new THREE.LineBasicMaterial({ color: "#f2f2ee" });
  group.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeL), white), new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeR), white));
  return group;
}

/** Guard rails 4 m outside the asphalt on both sides (one InstancedMesh; high preset only). */
export function makeBarriers(outline: number[][], g: Ground) {
  const items = walk(outline, g, 6);
  const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(0.35, 0.9, 6.1).translate(0, 0.55, 0), new THREE.MeshStandardMaterial({ color: "#aeb4ba", metalness: 0.5, roughness: 0.5 }), items.length * 2);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), one = new THREE.Vector3(1, 1, 1), y = new THREE.Vector3(0, 1, 0);
  items.forEach(({ p, dir, side }, i) => {
    q.setFromAxisAngle(y, Math.atan2(dir.x, dir.z));
    [1, -1].forEach((sgn, k) => {
      const pos = p.clone().addScaledVector(side, sgn * (TRACK_W / 2 + 4));
      pos.y = g.height(pos.x / g.S, -pos.z / g.S);
      mesh.setMatrixAt(2 * i + k, m.compose(pos, q, one));
    });
  });
  mesh.castShadow = true;
  return mesh;
}

/**
 * Light poles every 70 m, alternating sides. The lamp heads glow at night: `group.userData.lamp` is their
 * material, whose emissiveIntensity the render loop sets from the sun elevation (no real lights: cheap).
 */
export function makeLamps(outline: number[][], g: Ground) {
  const items = walk(outline, g, 70);
  const pole = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.15, 0.2, 10, 6).translate(0, 5, 0), new THREE.MeshStandardMaterial({ color: "#555b61", metalness: 0.6, roughness: 0.5 }), items.length);
  const lamp = new THREE.MeshStandardMaterial({ color: "#fff7d6", emissive: "#ffe9a8", emissiveIntensity: 0 });
  const head = new THREE.InstancedMesh(new THREE.BoxGeometry(1.4, 0.25, 0.6).translate(0, 10.1, 0), lamp, items.length);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), one = new THREE.Vector3(1, 1, 1), y = new THREE.Vector3(0, 1, 0);
  items.forEach(({ p, dir, side }, i) => {
    const pos = p.clone().addScaledVector(side, (i % 2 ? 1 : -1) * (TRACK_W / 2 + 7));
    pos.y = g.height(pos.x / g.S, -pos.z / g.S);
    m.compose(pos, q.setFromAxisAngle(y, Math.atan2(dir.x, dir.z)), one);
    pole.setMatrixAt(i, m);
    head.setMatrixAt(i, m);
  });
  const grp = new THREE.Group();
  grp.add(pole, head);
  grp.userData.lamp = lamp;
  return grp;
}

/**
 * Index of the outline point nearest to (x, y), in F1 coordinates.
 * @returns index into `outline`
 */
export function nearestIndex(outline: number[][], x: number, y: number) {
  let best = 0, bd = Infinity;
  outline.forEach(([a, b], i) => { const d = (a - x) ** 2 + (b - y) ** 2; if (d < bd) { bd = d; best = i; } });
  return best;
}

/** Red-and-white kerbs on both sides, within 40 m of each corner (single InstancedMesh). */
export function makeKerbs(scene: Scene, g: Ground) {
  const o = scene.circuit.outline, n = o.length;
  const items: { p: THREE.Vector3; yaw: number; red: boolean }[] = [];
  for (const c of scene.circuit.corners) {
    const k = nearestIndex(o, c.x, c.y);
    const pk = at(g, o[k][0], o[k][1]);
    for (let d = -80; d <= 80 && items.length < 6000; d++) {
      const a = o[(k + d + n) % n], b = o[(k + d + 1 + n) % n];
      if (at(g, a[0], a[1]).distanceTo(pk) > 40) continue;
      const pa = at(g, a[0], a[1], 0.2), pb = at(g, b[0], b[1], 0.2);
      const dir = pb.clone().sub(pa);
      const len = dir.length();
      if (len < 0.5) continue;
      const side = dir.clone().normalize().cross(new THREE.Vector3(0, 1, 0)).multiplyScalar(TRACK_W / 2 + 0.6);
      for (let s = 0; s < len; s += 1.6)
        for (const sgn of [1, -1])
          items.push({ p: pa.clone().addScaledVector(dir, s / len).addScaledVector(side, sgn), yaw: Math.atan2(dir.x, dir.z), red: Math.round(s / 1.6) % 2 === 0 });
    }
  }
  const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1.2, 0.12, 1.5), new THREE.MeshStandardMaterial({ roughness: 0.6 }), items.length);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), one = new THREE.Vector3(1, 1, 1);
  const red = new THREE.Color("#d8261c"), white = new THREE.Color("#f4f4f0");
  items.forEach((it, i) => {
    mesh.setMatrixAt(i, m.compose(it.p, q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), it.yaw), one));
    mesh.setColorAt(i, it.red ? red : white);
  });
  return mesh;
}

/**
 * Track frame at outline index i, used to place gantry, stands and pit building.
 * @returns position, forward direction, outward side vector and yaw
 */
function frameAt(o: number[][], i: number, g: Ground) {
  const n = o.length, a = o[(i - 2 + n) % n], b = o[(i + 2) % n];
  const p = at(g, o[i][0], o[i][1]);
  const dir = at(g, b[0], b[1]).sub(at(g, a[0], a[1])).setY(0).normalize();
  const side = dir.clone().cross(new THREE.Vector3(0, 1, 0)).normalize();
  return { p, dir, side, yaw: Math.atan2(dir.x, dir.z) };
}

/** Start gantry with the five lights and the chequered finish line, at outline point 0. */
export function makeGantry(scene: Scene, g: Ground) {
  const { p, side, yaw } = frameAt(scene.circuit.outline, 0, g);
  const grp = new THREE.Group();
  const steel = new THREE.MeshStandardMaterial({ color: "#2a2e33", metalness: 0.6, roughness: 0.4 });
  const span = TRACK_W + 6;
  for (const s of [-1, 1]) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.6, 9, 0.6), steel);
    post.position.copy(side.clone().multiplyScalar((s * span) / 2)).setY(4.5);
    grp.add(post);
  }
  const beam = new THREE.Mesh(new THREE.BoxGeometry(span, 1.6, 0.8), steel);
  beam.position.y = 9;
  beam.rotation.y = yaw + Math.PI / 2;
  grp.add(beam);
  for (let k = 0; k < 5; k++) {
    const light = new THREE.Mesh(new THREE.SphereGeometry(0.45, 12, 8), new THREE.MeshStandardMaterial({ color: "#3a0a08", emissive: "#ff2200", emissiveIntensity: 0.25 }));
    light.position.copy(side.clone().multiplyScalar((k - 2) * 1.6)).setY(9).add(new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw)).multiplyScalar(-0.45));
    grp.add(light);
  }
  const c = document.createElement("canvas");
  c.width = 16; c.height = 2;
  const ctx = c.getContext("2d")!;
  for (let i = 0; i < 16; i++) for (let j = 0; j < 2; j++) { ctx.fillStyle = (i + j) % 2 ? "#111" : "#fff"; ctx.fillRect(i, j, 1, 1); }
  const tex = new THREE.CanvasTexture(c);
  tex.magFilter = THREE.NearestFilter;
  const line = new THREE.Mesh(new THREE.PlaneGeometry(TRACK_W, 1.5), new THREE.MeshBasicMaterial({ map: tex, polygonOffset: true, polygonOffsetFactor: -4 }));
  line.rotation.set(-Math.PI / 2, 0, yaw + Math.PI / 2);
  line.position.y = 0.2;
  grp.add(line);
  grp.position.copy(p);
  return grp;
}

/**
 * Checks that a footprint does not overlap the track (e.g. a stand near another corner).
 * @param pts points in three.js coordinates
 * @param margin minimum distance from the outline, in meters
 * @returns true if every point is at least `margin` away from the track
 */
function clearOfTrack(o: number[][], g: Ground, pts: THREE.Vector3[], margin: number) {
  return pts.every((p) => {
    const [x, y] = o[nearestIndex(o, p.x / g.S, -p.z / g.S)];
    return Math.hypot(x * g.S - p.x, -y * g.S - p.z) >= margin;
  });
}

/**
 * World-space footprint corners (plus center) of `obj`, spanning x0..x1 on local X and length l on local Z.
 * @returns five points in three.js coordinates
 */
function footprint(obj: THREE.Object3D, x0: number, x1: number, l: number) {
  obj.updateMatrixWorld();
  return [[x0, -l / 2], [x1, -l / 2], [x0, l / 2], [x1, l / 2], [(x0 + x1) / 2, 0]].map(([x, z]) => new THREE.Vector3(x, 0, z).applyMatrix4(obj.matrixWorld));
}

/**
 * Stepped grandstands along the main straight (one side) and the pit building (opposite side).
 * Elements that would overlap the track are skipped.
 */
export function makeStands(scene: Scene, g: Ground) {
  const o = scene.circuit.outline, n = o.length;
  const grp = new THREE.Group();
  const seat = new THREE.MeshStandardMaterial({ color: "#9aa3ad", roughness: 0.8 });
  const roof = new THREE.MeshStandardMaterial({ color: "#d9dde2", roughness: 0.5 });
  const steps = new THREE.Shape();
  steps.moveTo(0, 0);
  for (let k = 0; k < 6; k++) { steps.lineTo(k * 3, k * 2 + 2); steps.lineTo((k + 1) * 3, k * 2 + 2); }
  steps.lineTo(18, 0);
  const standGeo = new THREE.ExtrudeGeometry(steps, { depth: 50, bevelEnabled: false });
  standGeo.translate(0, 0, -25);
  // main straight: from the last corner to the first one, across the finish line
  const last = nearestIndex(o, scene.circuit.corners.at(-1)!.x, scene.circuit.corners.at(-1)!.y);
  const first = nearestIndex(o, scene.circuit.corners[0].x, scene.circuit.corners[0].y);
  const straight: number[] = [];
  for (let i = last + 8; i % n !== (first - 6 + n) % n && straight.length < n; i++) straight.push(i % n);
  let lastPos: THREE.Vector3 | null = null;
  for (const i of straight) {
    const f = frameAt(o, i, g);
    if (lastPos && lastPos.distanceTo(f.p) < 60) continue;
    const stand = new THREE.Mesh(standGeo, seat);
    stand.castShadow = stand.receiveShadow = true;
    // rotated yaw+π: extrusion Z runs along the track, steps rise away from it along local X
    stand.position.copy(f.p).addScaledVector(f.side, TRACK_W / 2 + 8);
    stand.rotation.y = f.yaw + Math.PI;
    if (!clearOfTrack(o, g, footprint(stand, 0, 18, 50), TRACK_W / 2 + 3)) continue;
    const top = new THREE.Mesh(new THREE.BoxGeometry(20, 0.5, 50), roof);
    top.position.set(9, 16, 0);
    stand.add(top);
    grp.add(stand);
    lastPos = f.p;
  }
  // pit building: long block on the opposite side, around the finish line
  const f0 = frameAt(o, 0, g);
  const pits = new THREE.Mesh(new THREE.BoxGeometry(14, 9, 320), new THREE.MeshStandardMaterial({ color: "#e8e8e4", roughness: 0.6 }));
  pits.position.copy(f0.p).addScaledVector(f0.side, -(TRACK_W / 2 + 26)).setY(f0.p.y + 4.5);
  pits.rotation.y = f0.yaw;
  pits.castShadow = pits.receiveShadow = true;
  if (!clearOfTrack(o, g, footprint(pits, -7, 7, 320), TRACK_W / 2 + 3)) return grp;
  const glass = new THREE.Mesh(new THREE.BoxGeometry(14.2, 2.2, 318), new THREE.MeshStandardMaterial({ color: "#1d2a35", metalness: 0.8, roughness: 0.15 }));
  glass.position.y = 2.5;
  pits.add(glass);
  grp.add(pits);
  return grp;
}

/** Corner boards with number and OSM name, 30 m outside each corner. */
export function makeBoards(scene: Scene, g: Ground) {
  const grp = new THREE.Group();
  const o = scene.circuit.outline;
  for (const c of scene.circuit.corners) {
    const k = nearestIndex(o, c.x, c.y);
    const f = frameAt(o, k, g);
    const text = c.name ? `${c.number}  ${c.name}` : `Curva ${c.number}`;
    const cv = document.createElement("canvas");
    const ctx = cv.getContext("2d")!;
    ctx.font = "bold 44px 'Barlow Condensed', sans-serif";
    cv.width = Math.ceil(ctx.measureText(text).width) + 40; cv.height = 64;
    ctx.font = "bold 44px 'Barlow Condensed', sans-serif";
    ctx.fillStyle = "#ffd400"; ctx.fillRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = "#1a1500"; ctx.fillText(text, 20, 47);
    // fixed screen size: readable from afar without blocking the view up close
    const spr = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthWrite: false, sizeAttenuation: false }));
    spr.scale.set((cv.width / 64) * 0.022, 0.022, 1);
    spr.position.copy(f.p).addScaledVector(f.side, (c.angle > 180 ? 1 : -1) * 30).setY(f.p.y + 14);
    grp.add(spr);
  }
  return grp;
}

/** Polygon in F1 coordinates to a scaled THREE.Shape. */
const toShape = (pts: number[][], S: number) => new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x * S, y * S)));

/**
 * OSM buildings, extruded and triangulated by the `geo` service into one GLB mesh (already in
 * world coordinates): the browser only uploads it to the GPU. Flat shading derives the face
 * normals in the shader, which is why the file carries none.
 * @param url versioned GLB URL from the scene
 * @returns a group that receives the mesh once downloaded
 */
export function loadBuildings(url: string) {
  const grp = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: "#d6d2c8", roughness: 0.85, flatShading: true });
  new GLTFLoader().load(url, (gltf) => {
    gltf.scene.traverse((o) => {
      if (o instanceof THREE.Mesh) { o.material = mat; o.castShadow = o.receiveShadow = true; }
    });
    grp.add(gltf.scene);
  });
  return grp;
}

/**
 * Trees in the OSM woods, sampled by the `geo` service. Three InstancedMeshes: trunks, conifers (cones) and
 * broadleaves (spheres), picked per tree; only the instance matrices and colors are filled here.
 * @param limit maximum number of trees (lower with the low graphics preset)
 * @param full false = cones only, no trunks (low preset)
 */
export function makeTrees(scene: Scene, g: Ground, limit = Infinity, full = true) {
  const trees = scene.geo!.trees.slice(0, limit);
  const broad = (i: number) => full && i % 3 === 0;
  const nBroad = trees.filter((_, i) => broad(i)).length;
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.9 });
  const cones = new THREE.InstancedMesh(new THREE.ConeGeometry(3.2, 11, 7).translate(0, 5.5 + (full ? 1.5 : 0), 0), mat, trees.length - nBroad);
  const balls = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(4.2, 1).translate(0, 8, 0), mat, nBroad);
  const trunks = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.35, 0.5, 5, 5).translate(0, 2.5, 0), new THREE.MeshStandardMaterial({ color: "#5a4632", roughness: 1 }), full ? trees.length : 1);
  const m = new THREE.Matrix4(), c = new THREE.Color();
  let ci = 0, bi = 0;
  trees.forEach(([x, y, s, hue, light], i) => {
    m.makeScale(s, s, s).setPosition(at(g, x, y));
    if (full) trunks.setMatrixAt(i, m);
    const b = broad(i), mesh = b ? balls : cones, k = b ? bi++ : ci++;
    mesh.setMatrixAt(k, m);
    mesh.setColorAt(k, c.setHSL(hue + (b ? 0.04 : 0), 0.45, light + (b ? 0.04 : 0)));
  });
  cones.castShadow = balls.castShadow = true;
  const grp = new THREE.Group();
  grp.add(cones);
  if (full) grp.add(balls, trunks);
  return grp;
}

/** Flat water surfaces from OSM polygons. */
export function makeWater(scene: Scene, g: Ground) {
  const grp = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: "#2f5d7a", roughness: 0.15, metalness: 0.3, transparent: true, opacity: 0.85 });
  for (const poly of scene.geo!.water) {
    if (poly.length < 3) continue;
    const mesh = new THREE.Mesh(new THREE.ShapeGeometry(toShape(poly, g.S)), mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.y = g.height(poly[0][0], poly[0][1]) + 0.1;
    grp.add(mesh);
  }
  return grp;
}

/** Rain particles in a box that follows the camera (hidden by default). */
export function makeRain() {
  const n = 6000, pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { pos[i * 3] = (Math.random() - 0.5) * 400; pos[i * 3 + 1] = Math.random() * 200; pos[i * 3 + 2] = (Math.random() - 0.5) * 400; }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const rain = new THREE.Points(geo, new THREE.PointsMaterial({ color: "#aeb8c4", size: 0.6, transparent: true, opacity: 0.6 }));
  rain.visible = false;
  return rain;
}

/** Tyre sidewall color per compound. */
export const TYRE_COLOR: Record<string, string> = { SOFT: "#e8231c", MEDIUM: "#ffd400", HARD: "#f2f2f2", INTERMEDIATE: "#2fb34a", WET: "#2a6bd6" };

type CarPart = "body" | "carbon" | "rubber" | "rim" | "band" | "plate";
let CAR: Record<CarPart, THREE.BufferGeometry> | null = null;

/**
 * Car geometry, built once and shared by every car: all parts are baked into one merged geometry
 * per material. A car is therefore 6 meshes (6 draw calls) instead of ~35, which is what keeps
 * the per-frame cost low on modest clients. Units: meters, +Z forward, Y up.
 */
function carGeometries() {
  if (CAR) return CAR;
  const box = (w: number, h: number, l: number) => new THREE.BoxGeometry(w, h, l);
  // engine cover: side profile (high airbox in front, sloping back), extruded across the width
  const cover = new THREE.Shape([[0.2, 0.18], [0.25, 0.98], [-0.35, 0.98], [-1.9, 0.5], [-2.05, 0.2]].map(([z, y]) => new THREE.Vector2(z, y)));
  const coverGeo = new THREE.ExtrudeGeometry(cover, { depth: 0.62, bevelEnabled: true, bevelSize: 0.06, bevelThickness: 0.06, bevelSegments: 2 });
  coverGeo.rotateY(-Math.PI / 2).translate(0.31, 0, 0); // profile x -> forward; extrusion centered on the width
  const nose = new THREE.CylinderGeometry(0.07, 0.27, 1.75, 10).rotateX(Math.PI / 2);
  nose.scale(1, 0.62, 1);
  const tyreF = new THREE.CylinderGeometry(0.36, 0.36, 0.36, 22).rotateZ(Math.PI / 2);
  const tyreR = new THREE.CylinderGeometry(0.37, 0.37, 0.43, 22).rotateZ(Math.PI / 2);
  const rim = new THREE.CylinderGeometry(0.21, 0.21, 0.02, 16).rotateZ(Math.PI / 2);
  const band = new THREE.TorusGeometry(0.29, 0.03, 6, 22).rotateY(Math.PI / 2);
  const plate = new THREE.PlaneGeometry(0.34, 0.24);

  const parts: Record<CarPart, THREE.BufferGeometry[]> = { body: [], carbon: [], rubber: [], rim: [], band: [], plate: [] };
  /** Copies `geo` into the `part` bucket, rotated (x, then y) and translated. */
  const put = (part: CarPart, geo: THREE.BufferGeometry, x: number, y: number, z: number, rx = 0, ry = 0) => {
    const g = (geo.index ? geo.toNonIndexed() : geo.clone()).rotateX(rx).rotateY(ry).translate(x, y, z);
    g.deleteAttribute("uv"); // only the number plates are textured; keeps every bucket mergeable
    parts[part].push(g);
  };
  put("carbon", box(1.45, 0.05, 3.7), 0, 0.08, -0.2);
  put("body", box(0.78, 0.5, 1.5), 0, 0.42, 0.55);
  put("body", nose, 0, 0.3, 2.05);
  put("body", coverGeo, 0, 0, 0);
  put("body", box(0.025, 0.32, 0.95), 0, 0.98, -1.25);
  for (const s of [-1, 1]) {
    put("body", box(0.42, 0.36, 1.55), s * 0.56, 0.33, -0.25);
    put("carbon", box(0.03, 0.24, 0.6), s * 0.97, 0.17, 2.72);
    put("carbon", box(0.03, 0.55, 0.62), s * 0.5, 0.82, -2.2);
    put("carbon", box(0.5, 0.03, 0.06), s * 0.55, 0.33, 1.6);
    put("carbon", box(0.5, 0.03, 0.06), s * 0.55, 0.36, -1.6);
    for (const [z, tyre] of [[1.6, tyreF], [-1.6, tyreR]] as const) {
      const x = s * (z > 0 ? 0.83 : 0.81), w = (z > 0 ? 0.18 : 0.215) + 0.005;
      put("rubber", tyre, x, 0.36, z);
      put("rim", rim, x + s * w, 0.36, z);
      put("band", band, x + s * (w - 0.01), 0.36, z);
    }
  }
  put("body", box(1.95, 0.04, 0.42), 0, 0.11, 2.75);
  put("carbon", box(1.9, 0.03, 0.22), 0, 0.2, 2.6, -0.35);
  put("carbon", box(1.0, 0.05, 0.34), 0, 0.95, -2.25);
  put("body", box(1.0, 0.04, 0.2), 0, 1.07, -2.15, -0.3);
  put("carbon", box(0.06, 0.48, 0.08), 0, 0.6, -2.12);
  put("carbon", new THREE.TorusGeometry(0.3, 0.035, 6, 18, Math.PI).rotateX(-Math.PI / 2), 0, 0.84, 0.3);
  put("carbon", box(0.05, 0.24, 0.05), 0, 0.73, 0.62);
  // race-number plates keep their UVs: on the nose and on both sides of the fin
  const plates = [plate.clone().scale(0.9, 0.9, 1).rotateX(-Math.PI / 2 + 0.12).translate(0, 0.42, 2.0),
    ...[-1, 1].map((s) => plate.clone().rotateY((s * Math.PI) / 2).translate(s * 0.016, 1.0, -1.25))];
  CAR = Object.fromEntries((Object.keys(parts) as CarPart[]).map((k) => [k, k === "plate" ? mergeGeometries(plates.map((g) => g.toNonIndexed())) : mergeGeometries(parts[k])])) as Record<CarPart, THREE.BufferGeometry>;
  return CAR;
}

const CARBON = new THREE.MeshStandardMaterial({ color: "#16181b", roughness: 0.5, metalness: 0.3 });
const RUBBER = new THREE.MeshStandardMaterial({ color: "#1b1b1b", roughness: 0.9 });
const RIM = new THREE.MeshStandardMaterial({ color: "#3a3d42", metalness: 0.8, roughness: 0.3 });

/** Race-number texture on the team color. */
function numberTexture(num: string, team: string) {
  const c = document.createElement("canvas");
  c.width = 128; c.height = 90;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = team; ctx.fillRect(0, 0, 128, 90);
  ctx.fillStyle = "#fff"; ctx.font = "bold 72px 'Barlow Condensed', sans-serif"; ctx.textAlign = "center";
  ctx.fillText(num, 64, 74);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/**
 * Procedural F1 car with team livery, race number and compound-colored tyre sidewalls.
 * @param d driver (livery, number, label)
 * @param ghost translucent ghost variant without number, label or shadows
 * @returns a wrapper group; `userData.tyreMat` is the sidewall material to recolor and
 *          `userData.label` the name sprite (absent for ghosts)
 */
export function makeCar(d?: Driver, ghost = false) {
  const g = carGeometries();
  const teamHex = `#${d?.team_colour ?? "888888"}`;
  const fade = (m: THREE.MeshStandardMaterial) => (ghost ? Object.assign(m.clone(), { transparent: true, opacity: 0.3, depthWrite: false }) : m);
  const tyreMat = fade(new THREE.MeshStandardMaterial({ color: "#f2f2f2", roughness: 0.6 }));
  const mats: [CarPart, THREE.Material][] = [
    ["body", fade(new THREE.MeshStandardMaterial({ color: teamHex, metalness: 0.35, roughness: 0.35 }))],
    ["carbon", fade(CARBON)], ["rubber", fade(RUBBER)], ["rim", fade(RIM)], ["band", tyreMat],
  ];
  if (!ghost && d) mats.push(["plate", new THREE.MeshBasicMaterial({ map: numberTexture(String(d.driver_number), teamHex) })]);
  const car = new THREE.Group();
  for (const [part, mat] of mats) {
    const mesh = new THREE.Mesh(g[part], mat);
    mesh.castShadow = !ghost;
    car.add(mesh);
  }
  car.scale.setScalar(CAR_SCALE);
  if (!ghost) {
    const c = document.createElement("canvas");
    c.width = 128; c.height = 48;
    const ctx = c.getContext("2d")!;
    ctx.fillStyle = "#000b"; ctx.fillRect(0, 0, 128, 48);
    ctx.fillStyle = teamHex; ctx.fillRect(0, 0, 8, 48);
    ctx.fillStyle = "#fff"; ctx.font = "bold 32px 'Barlow Condensed', sans-serif"; ctx.fillText(d?.name_acronym ?? "?", 18, 36);
    const label = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false, sizeAttenuation: false }));
    label.scale.set(0.07 / CAR_SCALE, 0.026 / CAR_SCALE, 1);
    label.position.y = 2.2;
    label.renderOrder = 10;
    car.add(label);
    car.userData.label = label;
  }
  const wrapper = new THREE.Group();
  wrapper.add(car);
  wrapper.userData.tyreMat = tyreMat;
  wrapper.userData.label = car.userData.label;
  return wrapper;
}
