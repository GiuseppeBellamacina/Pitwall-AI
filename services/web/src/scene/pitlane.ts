// The pit lane and the garages behind it, where the cars really drive in the race (learned by `geo` from their positions).

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { type Ground, onGround } from "./ground";
import { frameAt } from "./track";

/** Side of the track the pit lane is on: +1 right of the direction of travel. Without data most circuits have it on the right. */
export const pitSide = (scene: Scene): 1 | -1 => scene.circuit.pitLane?.side ?? 1;

/** Outline index of the start/finish line (the data says where the cars start their laps). */
export const finishIndex = (scene: Scene) => scene.circuit.pitLane?.finish ?? 0;

const GARAGE_DEPTH = 12; // m, across the track
const GARAGE_LENGTH = 16; // m, along the track, one door each
const GAP = 1.2; // m between two garages

/** Asphalt strip over the stretch of the lane, a pit wall and a row of garages behind it; nothing without a learned pit lane. */
export function makePitLane(scene: Scene, g: Ground) {
  const grp = new THREE.Group();
  const lane = scene.circuit.pitLane;
  if (lane?.side == null || lane.inner == null || lane.outer == null || lane.start == null || lane.end == null) return grp;
  const o = scene.circuit.outline,
    n = o.length,
    side = lane.side;
  const count = ((lane.end - lane.start + n) % n) + 1;
  const at = (i: number, offset: number, lift = 0) => {
    const f = frameAt(o, i % n, g);
    return onGround(g, o[i % n][0], o[i % n][1], lift).addScaledVector(f.side, side * offset);
  };

  // asphalt: one strip from the inner to the outer edge of where the cars drive, a little wider
  const a = lane.inner - 1.5,
    b = lane.outer + 1.5;
  const pos: number[] = [];
  const idx: number[] = [];
  for (let k = 0; k < count; k++) {
    const i = lane.start + k;
    for (const v of [at(i, a, 0.3), at(i, b, 0.3)]) pos.push(v.x, v.y, v.z);
    if (k) {
      const q = 2 * k;
      idx.push(q - 2, q - 1, q, q - 1, q + 1, q);
    }
  }
  const strip = new THREE.BufferGeometry();
  strip.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  strip.setIndex(idx);
  strip.computeVertexNormals();
  const asphalt = new THREE.Mesh(strip, new THREE.MeshStandardMaterial({ color: "#30343a", roughness: 0.95, side: THREE.DoubleSide }));
  asphalt.receiveShadow = true;
  grp.add(asphalt);

  // garages: boxes along the lane, step by step (the lane may bend), with a roof slab and a dark door on the lane side
  const front = lane.outer + 3; // face of the garages, 3 m behind the farthest car
  const garages: { p: THREE.Vector3; yaw: number; length: number }[] = [];
  let run = 0;
  let from = at(lane.start, front);
  for (let k = 1; k < count; k++) {
    const p = at(lane.start + k, front);
    run += p.distanceTo(from);
    from = p;
    if (run >= GARAGE_LENGTH + GAP) {
      const i = lane.start + k;
      const f = frameAt(o, i % n, g);
      garages.push({ p: at(i, front + GARAGE_DEPTH / 2), yaw: f.yaw, length: GARAGE_LENGTH });
      run = 0;
    }
  }
  const box = new THREE.BoxGeometry(1, 1, 1);
  const parts: [THREE.Material, (x: { p: THREE.Vector3; yaw: number; length: number }) => THREE.Matrix4][] = [
    [
      new THREE.MeshStandardMaterial({ color: "#e8e8e4", roughness: 0.6 }),
      (x) => compose(x.p.clone().setY(x.p.y + 3), x.yaw, new THREE.Vector3(GARAGE_DEPTH, 6, x.length)),
    ],
    [
      new THREE.MeshStandardMaterial({ color: "#c9ccd1", roughness: 0.5 }),
      (x) => compose(x.p.clone().setY(x.p.y + 6.3), x.yaw, new THREE.Vector3(GARAGE_DEPTH + 3, 0.5, x.length + 0.6)),
    ],
    [
      new THREE.MeshStandardMaterial({ color: "#141a20", metalness: 0.5, roughness: 0.3 }),
      (x) => {
        const toLane = new THREE.Vector3(Math.cos(x.yaw), 0, -Math.sin(x.yaw)).multiplyScalar(side); // from the garage toward the track
        return compose(
          x.p
            .clone()
            .addScaledVector(toLane, -GARAGE_DEPTH / 2 + 0.05)
            .setY(x.p.y + 2),
          x.yaw,
          new THREE.Vector3(0.2, 3.6, x.length * 0.7),
        );
      },
    ],
  ];
  for (const [mat, matrix] of parts) {
    const mesh = new THREE.InstancedMesh(box, mat, garages.length);
    for (const [i, x] of garages.entries()) mesh.setMatrixAt(i, matrix(x));
    mesh.castShadow = mesh.receiveShadow = true;
    grp.add(mesh);
  }
  // pit wall between the lane and the pit boxes' working area
  const wall = new THREE.InstancedMesh(box, new THREE.MeshStandardMaterial({ color: "#b9bcc2", roughness: 0.7 }), count - 1);
  for (let k = 0; k + 1 < count; k++) {
    const i = lane.start + k;
    const p = at(i, lane.outer + 1.5),
      q = at(i + 1, lane.outer + 1.5);
    const mid = p.clone().add(q).multiplyScalar(0.5);
    const yaw = Math.atan2(q.x - p.x, q.z - p.z);
    wall.setMatrixAt(k, compose(mid.setY(mid.y + 0.5), yaw, new THREE.Vector3(0.4, 1, p.distanceTo(q) + 0.05)));
  }
  grp.add(wall);
  return grp;
}

/** Matrix of a unit box turned by `yaw` around Y, scaled and placed. */
function compose(p: THREE.Vector3, yaw: number, scale: THREE.Vector3) {
  return new THREE.Matrix4().compose(p, new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), yaw), scale);
}
