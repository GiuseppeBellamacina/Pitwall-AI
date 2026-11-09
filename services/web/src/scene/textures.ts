// Procedural canvas textures.

import * as THREE from "three";

/** Speckled noise texture over a base color, `size` px square. */
export function grainTexture(size: number, base: string, grain: number, seed = 1) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, size, size);
  let r = seed;
  const rnd = () => {
    r = (r * 1664525 + 1013904223) >>> 0;
    return r / 4294967296;
  };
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

/** Race-number texture on the team color. */
export function numberTexture(num: string, team: string) {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 90;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = team;
  ctx.fillRect(0, 0, 128, 90);
  ctx.fillStyle = "#fff";
  ctx.font = "bold 72px 'Barlow Condensed', sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(num, 64, 74);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
