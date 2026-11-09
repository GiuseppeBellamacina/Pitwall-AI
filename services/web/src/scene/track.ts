// The road: asphalt ribbon, guard rails, light poles and kerbs.

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { TRACK_W } from "./constants";
import { type Ground, onGround } from "./ground";
import { grainTexture } from "./textures";

/** Points every `step` meters along the closed outline, with the horizontal direction and the side vector. */
function walk(outline: number[][], g: Ground, step: number) {
  const out: { p: THREE.Vector3; dir: THREE.Vector3; side: THREE.Vector3 }[] = [];
  const up = new THREE.Vector3(0, 1, 0);
  let next = 0; // distance (m) to the next sample inside the current segment
  for (let i = 0; i < outline.length; i++) {
    const [x0, y0] = outline[i],
      [x1, y1] = outline[(i + 1) % outline.length];
    const a = onGround(g, x0, y0),
      b = onGround(g, x1, y1);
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

/** Asphalt ribbon with white edge lines; level across, `ground()` shapes the terrain to it. */
export function makeTrack(outline: number[][], g: Ground, high = true) {
  const pts = [...outline, outline[0]].map(([x, y]) => onGround(g, x, y));
  const pos: number[] = [],
    uvs: number[] = [],
    idx: number[] = [],
    edgeL: THREE.Vector3[] = [],
    edgeR: THREE.Vector3[] = [];
  const up = new THREE.Vector3(0, 1, 0);
  let dist = 0;
  pts.forEach((p, i) => {
    if (i) dist += p.distanceTo(pts[i - 1]);
    const t = pts[Math.min(i + 1, pts.length - 1)]
      .clone()
      .sub(pts[Math.max(i - 1, 0)])
      .setY(0)
      .normalize();
    const side = t
      .clone()
      .cross(up)
      .normalize()
      .multiplyScalar(TRACK_W / 2);
    const l = p
        .clone()
        .add(side)
        .setY(p.y + 0.3),
      r = p
        .clone()
        .sub(side)
        .setY(p.y + 0.3);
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
  const asphalt = new THREE.Mesh(
    geo,
    new THREE.MeshStandardMaterial({
      map: grainTexture(high ? 256 : 64, "#3b3f45", 0.35),
      roughness: 0.95,
      side: THREE.DoubleSide,
      polygonOffset: true,
      polygonOffsetFactor: -4,
      polygonOffsetUnits: -4,
    }),
  );
  asphalt.receiveShadow = true;
  group.add(asphalt);
  const white = new THREE.LineBasicMaterial({ color: "#f2f2ee" });
  group.add(
    new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeL), white),
    new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeR), white),
  );
  return group;
}

/** Guard rails 4 m outside the asphalt on both sides (one InstancedMesh; high preset only). */
export function makeBarriers(outline: number[][], g: Ground) {
  const items = walk(outline, g, 6);
  const mesh = new THREE.InstancedMesh(
    new THREE.BoxGeometry(0.35, 0.9, 6.1).translate(0, 0.55, 0),
    new THREE.MeshStandardMaterial({ color: "#aeb4ba", metalness: 0.5, roughness: 0.5 }),
    items.length * 2,
  );
  const m = new THREE.Matrix4(),
    q = new THREE.Quaternion(),
    one = new THREE.Vector3(1, 1, 1),
    y = new THREE.Vector3(0, 1, 0);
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

/** Light poles every 70 m; the render loop drives `userData.lamp`.emissiveIntensity from the sun (fake glow, no real lights). */
export function makeLamps(outline: number[][], g: Ground) {
  const items = walk(outline, g, 70);
  const pole = new THREE.InstancedMesh(
    new THREE.CylinderGeometry(0.15, 0.2, 10, 6).translate(0, 5, 0),
    new THREE.MeshStandardMaterial({ color: "#555b61", metalness: 0.6, roughness: 0.5 }),
    items.length,
  );
  const lamp = new THREE.MeshStandardMaterial({ color: "#fff7d6", emissive: "#ffe9a8", emissiveIntensity: 0 });
  const head = new THREE.InstancedMesh(new THREE.BoxGeometry(1.4, 0.25, 0.6).translate(0, 10.1, 0), lamp, items.length);
  const m = new THREE.Matrix4(),
    q = new THREE.Quaternion(),
    one = new THREE.Vector3(1, 1, 1),
    y = new THREE.Vector3(0, 1, 0);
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

/** Index of the outline point nearest to (x, y), in F1 coordinates. */
export function nearestIndex(outline: number[][], x: number, y: number) {
  let best = 0,
    bd = Infinity;
  outline.forEach(([a, b], i) => {
    const d = (a - x) ** 2 + (b - y) ** 2;
    if (d < bd) {
      bd = d;
      best = i;
    }
  });
  return best;
}

/** Red-and-white kerbs on both sides, within 40 m of each corner (single InstancedMesh). */
export function makeKerbs(scene: Scene, g: Ground) {
  const o = scene.circuit.outline,
    n = o.length;
  const items: { p: THREE.Vector3; yaw: number; red: boolean }[] = [];
  for (const c of scene.circuit.corners) {
    const k = nearestIndex(o, c.x, c.y);
    const pk = onGround(g, o[k][0], o[k][1]);
    for (let d = -80; d <= 80 && items.length < 6000; d++) {
      const a = o[(k + d + n) % n],
        b = o[(k + d + 1 + n) % n];
      if (onGround(g, a[0], a[1]).distanceTo(pk) > 40) continue;
      const pa = onGround(g, a[0], a[1], 0.2),
        pb = onGround(g, b[0], b[1], 0.2);
      const dir = pb.clone().sub(pa);
      const len = dir.length();
      if (len < 0.5) continue;
      const side = dir
        .clone()
        .normalize()
        .cross(new THREE.Vector3(0, 1, 0))
        .multiplyScalar(TRACK_W / 2 + 0.6);
      for (let s = 0; s < len; s += 1.6)
        for (const sgn of [1, -1])
          items.push({
            p: pa
              .clone()
              .addScaledVector(dir, s / len)
              .addScaledVector(side, sgn),
            yaw: Math.atan2(dir.x, dir.z),
            red: Math.round(s / 1.6) % 2 === 0,
          });
    }
  }
  const mesh = new THREE.InstancedMesh(
    new THREE.BoxGeometry(1.2, 0.12, 1.5),
    new THREE.MeshStandardMaterial({ roughness: 0.6 }),
    items.length,
  );
  const m = new THREE.Matrix4(),
    q = new THREE.Quaternion(),
    one = new THREE.Vector3(1, 1, 1);
  const red = new THREE.Color("#d8261c"),
    white = new THREE.Color("#f4f4f0");
  items.forEach((it, i) => {
    mesh.setMatrixAt(i, m.compose(it.p, q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), it.yaw), one));
    mesh.setColorAt(i, it.red ? red : white);
  });
  return mesh;
}

/** Track frame at outline index i, used to place gantry, stands, pit lane and garages. */
export function frameAt(o: number[][], i: number, g: Ground) {
  const n = o.length,
    a = o[(i - 2 + n) % n],
    b = o[(i + 2) % n];
  const p = onGround(g, o[i][0], o[i][1]);
  const dir = onGround(g, b[0], b[1])
    .sub(onGround(g, a[0], a[1]))
    .setY(0)
    .normalize();
  const side = dir
    .clone()
    .cross(new THREE.Vector3(0, 1, 0))
    .normalize();
  return { p, dir, side, yaw: Math.atan2(dir.x, dir.z) };
}
