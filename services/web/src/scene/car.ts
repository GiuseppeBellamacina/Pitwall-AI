// The procedural F1 car (one geometry per material, shared by every car).

import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Driver } from "../types/race";
import { CAR_SCALE } from "./constants";
import { numberTexture } from "./textures";

/** Tyre sidewall color per compound. */
export const TYRE_COLOR: Record<string, string> = {
  SOFT: "#e8231c",
  MEDIUM: "#ffd400",
  HARD: "#f2f2f2",
  INTERMEDIATE: "#2fb34a",
  WET: "#2a6bd6",
};

type CarPart = "body" | "carbon" | "rubber" | "rim" | "band" | "plate";

export let CAR: Record<CarPart, THREE.BufferGeometry> | null = null;

/** Shared car geometry, merged per material (6 draw calls per car instead of ~35). Meters, +Z forward, Y up. */
function carGeometries() {
  if (CAR) return CAR;
  const box = (w: number, h: number, l: number) => new THREE.BoxGeometry(w, h, l);
  const cover = new THREE.Shape(
    [
      [0.2, 0.18],
      [0.25, 0.98],
      [-0.35, 0.98],
      [-1.9, 0.5],
      [-2.05, 0.2],
    ].map(([z, y]) => new THREE.Vector2(z, y)),
  );
  const coverGeo = new THREE.ExtrudeGeometry(cover, {
    depth: 0.62,
    bevelEnabled: true,
    bevelSize: 0.06,
    bevelThickness: 0.06,
    bevelSegments: 2,
  });
  coverGeo.rotateY(-Math.PI / 2).translate(0.31, 0, 0); // profile x -> forward; extrusion centered on the width
  const nose = new THREE.CylinderGeometry(0.07, 0.27, 1.75, 10).rotateX(Math.PI / 2);
  nose.scale(1, 0.62, 1);
  const tyreF = new THREE.CylinderGeometry(0.36, 0.36, 0.36, 22).rotateZ(Math.PI / 2);
  const tyreR = new THREE.CylinderGeometry(0.37, 0.37, 0.43, 22).rotateZ(Math.PI / 2);
  const rim = new THREE.CylinderGeometry(0.21, 0.21, 0.02, 16).rotateZ(Math.PI / 2);
  const band = new THREE.TorusGeometry(0.29, 0.03, 6, 22).rotateY(Math.PI / 2);
  const plate = new THREE.PlaneGeometry(0.34, 0.24);

  const parts: Record<CarPart, THREE.BufferGeometry[]> = { body: [], carbon: [], rubber: [], rim: [], band: [], plate: [] };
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
    for (const [z, tyre] of [
      [1.6, tyreF],
      [-1.6, tyreR],
    ] as const) {
      const x = s * (z > 0 ? 0.83 : 0.81),
        w = (z > 0 ? 0.18 : 0.215) + 0.005;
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
  const plates = [
    plate
      .clone()
      .scale(0.9, 0.9, 1)
      .rotateX(-Math.PI / 2 + 0.12)
      .translate(0, 0.42, 2.0),
    ...[-1, 1].map((s) =>
      plate
        .clone()
        .rotateY((s * Math.PI) / 2)
        .translate(s * 0.016, 1.0, -1.25),
    ),
  ];
  CAR = Object.fromEntries(
    (Object.keys(parts) as CarPart[]).map((k) => [
      k,
      k === "plate" ? mergeGeometries(plates.map((g) => g.toNonIndexed())) : mergeGeometries(parts[k]),
    ]),
  ) as Record<CarPart, THREE.BufferGeometry>;
  return CAR;
}

const CARBON = new THREE.MeshStandardMaterial({ color: "#16181b", roughness: 0.5, metalness: 0.3 });

const RUBBER = new THREE.MeshStandardMaterial({ color: "#1b1b1b", roughness: 0.9 });

const RIM = new THREE.MeshStandardMaterial({ color: "#3a3d42", metalness: 0.8, roughness: 0.3 });

/** Procedural F1 car; `userData.tyreMat` colors the sidewalls, `userData.label` is the name sprite (none for ghosts). */
export function makeCar(d?: Driver, ghost = false) {
  const g = carGeometries();
  const teamHex = `#${d?.team_colour ?? "888888"}`;
  const fade = (m: THREE.MeshStandardMaterial) =>
    ghost ? Object.assign(m.clone(), { transparent: true, opacity: 0.3, depthWrite: false }) : m;
  const tyreMat = fade(new THREE.MeshStandardMaterial({ color: "#f2f2f2", roughness: 0.6 }));
  const mats: [CarPart, THREE.Material][] = [
    ["body", fade(new THREE.MeshStandardMaterial({ color: teamHex, metalness: 0.35, roughness: 0.35 }))],
    ["carbon", fade(CARBON)],
    ["rubber", fade(RUBBER)],
    ["rim", fade(RIM)],
    ["band", tyreMat],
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
    c.width = 128;
    c.height = 48;
    const ctx = c.getContext("2d")!;
    ctx.fillStyle = "#000b";
    ctx.fillRect(0, 0, 128, 48);
    ctx.fillStyle = teamHex;
    ctx.fillRect(0, 0, 8, 48);
    ctx.fillStyle = "#fff";
    ctx.font = "bold 32px 'Barlow Condensed', sans-serif";
    ctx.fillText(d?.name_acronym ?? "?", 18, 36);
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
