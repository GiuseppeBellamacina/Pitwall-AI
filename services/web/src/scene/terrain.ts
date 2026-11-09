// Terrain mesh with relief and satellite texture.

import * as THREE from "three";
import type { Scene } from "../types/scene";
import { type Ground, onGround } from "./ground";

/** Terrain mesh with relief and satellite texture (UVs computed by `geo` on the grid). */
export function makeTerrain(scene: Scene, g: Ground, satellite?: string, res = 320) {
  const t = scene.geo!.terrain;
  // finer than the server grid (~25 m cells) to resolve the road corridor carved by `ground()`; UVs interpolated from the server's
  const pos: number[] = [],
    uvs: number[] = [],
    idx: number[] = [];
  const uvAt = (fx: number, fy: number, c: number) => {
    const i = Math.min(Math.floor(fx), t.cols - 2),
      j = Math.min(Math.floor(fy), t.rows - 2),
      u = fx - i,
      v = fy - j;
    const q = (a: number, b: number) => t.uvs[2 * (b * t.cols + a) + c];
    return (q(i, j) * (1 - u) + q(i + 1, j) * u) * (1 - v) + (q(i, j + 1) * (1 - u) + q(i + 1, j + 1) * u) * v;
  };
  for (let j = 0; j < res; j++)
    for (let i = 0; i < res; i++) {
      const x = t.minX + ((t.maxX - t.minX) * i) / (res - 1),
        y = t.minY + ((t.maxY - t.minY) * j) / (res - 1);
      const p = onGround(g, x, y, -0.3);
      pos.push(p.x, p.y, p.z);
      const fx = (i / (res - 1)) * (t.cols - 1),
        fy = (j / (res - 1)) * (t.rows - 1);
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
