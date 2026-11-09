// Trees, water and rain.

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { type Ground, onGround } from "./ground";

/** Polygon in F1 coordinates to a scaled THREE.Shape. */
const toShape = (pts: number[][], S: number) => new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x * S, y * S)));

/** Trees sampled by `geo`: instanced trunks, conifers (cones) and broadleaves (spheres). */
export function makeTrees(scene: Scene, g: Ground, limit = Infinity, full = true) {
  const trees = scene.geo!.trees.slice(0, limit);
  const broad = (i: number) => full && i % 3 === 0;
  const nBroad = trees.filter((_, i) => broad(i)).length;
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.9 });
  const cones = new THREE.InstancedMesh(
    new THREE.ConeGeometry(3.2, 11, 7).translate(0, 5.5 + (full ? 1.5 : 0), 0),
    mat,
    trees.length - nBroad,
  );
  const balls = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(4.2, 1).translate(0, 8, 0), mat, nBroad);
  const trunks = new THREE.InstancedMesh(
    new THREE.CylinderGeometry(0.35, 0.5, 5, 5).translate(0, 2.5, 0),
    new THREE.MeshStandardMaterial({ color: "#5a4632", roughness: 1 }),
    full ? trees.length : 1,
  );
  const m = new THREE.Matrix4(),
    c = new THREE.Color();
  let ci = 0,
    bi = 0;
  trees.forEach(([x, y, s, hue, light], i) => {
    m.makeScale(s, s, s).setPosition(onGround(g, x, y));
    if (full) trunks.setMatrixAt(i, m);
    const b = broad(i),
      mesh = b ? balls : cones,
      k = b ? bi++ : ci++;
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
  const n = 6000,
    pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    pos[i * 3] = (Math.random() - 0.5) * 400;
    pos[i * 3 + 1] = Math.random() * 200;
    pos[i * 3 + 2] = (Math.random() - 0.5) * 400;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const rain = new THREE.Points(geo, new THREE.PointsMaterial({ color: "#aeb8c4", size: 0.6, transparent: true, opacity: 0.6 }));
  rain.visible = false;
  return rain;
}
