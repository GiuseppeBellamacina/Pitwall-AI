// Built around the track: start gantry, grandstands, pit building and corner boards.

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { TRACK_W } from "./constants";
import { type Ground, onGround } from "./ground";
import { nearestIndex } from "./track";

/** Track frame at outline index i, used to place gantry, stands and pit building. */
function frameAt(o: number[][], i: number, g: Ground) {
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
    const light = new THREE.Mesh(
      new THREE.SphereGeometry(0.45, 12, 8),
      new THREE.MeshStandardMaterial({ color: "#3a0a08", emissive: "#ff2200", emissiveIntensity: 0.25 }),
    );
    light.position
      .copy(side.clone().multiplyScalar((k - 2) * 1.6))
      .setY(9)
      .add(new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw)).multiplyScalar(-0.45));
    grp.add(light);
  }
  const c = document.createElement("canvas");
  c.width = 16;
  c.height = 2;
  const ctx = c.getContext("2d")!;
  for (let i = 0; i < 16; i++)
    for (let j = 0; j < 2; j++) {
      ctx.fillStyle = (i + j) % 2 ? "#111" : "#fff";
      ctx.fillRect(i, j, 1, 1);
    }
  const tex = new THREE.CanvasTexture(c);
  tex.magFilter = THREE.NearestFilter;
  const line = new THREE.Mesh(
    new THREE.PlaneGeometry(TRACK_W, 1.5),
    new THREE.MeshBasicMaterial({ map: tex, polygonOffset: true, polygonOffsetFactor: -4 }),
  );
  line.rotation.set(-Math.PI / 2, 0, yaw + Math.PI / 2);
  line.position.y = 0.2;
  grp.add(line);
  grp.position.copy(p);
  return grp;
}

/** Checks that a footprint does not overlap the track (e.g. a stand near another corner). */
function clearOfTrack(o: number[][], g: Ground, pts: THREE.Vector3[], margin: number) {
  return pts.every((p) => {
    const [x, y] = o[nearestIndex(o, p.x / g.S, -p.z / g.S)];
    return Math.hypot(x * g.S - p.x, -y * g.S - p.z) >= margin;
  });
}

/** World-space footprint corners (plus center) of `obj`, spanning x0..x1 on local X and length l on local Z. */
function footprint(obj: THREE.Object3D, x0: number, x1: number, l: number) {
  obj.updateMatrixWorld();
  return [
    [x0, -l / 2],
    [x1, -l / 2],
    [x0, l / 2],
    [x1, l / 2],
    [(x0 + x1) / 2, 0],
  ].map(([x, z]) => new THREE.Vector3(x, 0, z).applyMatrix4(obj.matrixWorld));
}

/** Grandstands on the main straight and the pit building opposite; anything overlapping the track is skipped. */
export function makeStands(scene: Scene, g: Ground) {
  const o = scene.circuit.outline,
    n = o.length;
  const grp = new THREE.Group();
  const seat = new THREE.MeshStandardMaterial({ color: "#9aa3ad", roughness: 0.8 });
  const roof = new THREE.MeshStandardMaterial({ color: "#d9dde2", roughness: 0.5 });
  const steps = new THREE.Shape();
  steps.moveTo(0, 0);
  for (let k = 0; k < 6; k++) {
    steps.lineTo(k * 3, k * 2 + 2);
    steps.lineTo((k + 1) * 3, k * 2 + 2);
  }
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
  pits.position
    .copy(f0.p)
    .addScaledVector(f0.side, -(TRACK_W / 2 + 26))
    .setY(f0.p.y + 4.5);
  pits.rotation.y = f0.yaw;
  pits.castShadow = pits.receiveShadow = true;
  if (!clearOfTrack(o, g, footprint(pits, -7, 7, 320), TRACK_W / 2 + 3)) return grp;
  const glass = new THREE.Mesh(
    new THREE.BoxGeometry(14.2, 2.2, 318),
    new THREE.MeshStandardMaterial({ color: "#1d2a35", metalness: 0.8, roughness: 0.15 }),
  );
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
    cv.width = Math.ceil(ctx.measureText(text).width) + 40;
    cv.height = 64;
    ctx.font = "bold 44px 'Barlow Condensed', sans-serif";
    ctx.fillStyle = "#ffd400";
    ctx.fillRect(0, 0, cv.width, cv.height);
    ctx.fillStyle = "#1a1500";
    ctx.fillText(text, 20, 47);
    // fixed screen size: readable from afar without blocking the view up close
    const spr = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthWrite: false, sizeAttenuation: false }));
    spr.scale.set((cv.width / 64) * 0.022, 0.022, 1);
    spr.position
      .copy(f.p)
      .addScaledVector(f.side, (c.angle > 180 ? 1 : -1) * 30)
      .setY(f.p.y + 14);
    grp.add(spr);
  }
  return grp;
}
