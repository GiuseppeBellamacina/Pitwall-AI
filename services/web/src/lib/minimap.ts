// Geometry of the minimap overlays, in F1 coordinates (x, y; 1 unit = 0.1 m).
import type { PitLane } from "../types/scene";

const UNITS_PER_M = 10;

/** Unit vector to the right of the direction of travel at outline index i (F1 frame, y up). */
function rightNormal(outline: number[][], i: number): [number, number] {
  const n = outline.length;
  const a = outline[(i - 1 + n) % n],
    b = outline[(i + 1) % n];
  const dx = b[0] - a[0],
    dy = b[1] - a[1];
  const len = Math.hypot(dx, dy) || 1;
  return [dy / len, -dx / len];
}

/** The pit lane as a line: the outline stretch it spans, moved sideways to where the cars drive in it. */
export function pitLanePoints(outline: number[][], lane: PitLane | null | undefined): number[][] {
  const { side, inner, outer, start, end } = lane ?? {};
  if (side == null || inner == null || outer == null || start == null || end == null) return [];
  const n = outline.length;
  const offset = ((inner + outer) / 2) * side * UNITS_PER_M;
  const count = ((end - start + n) % n) + 1;
  return Array.from({ length: count }, (_, k) => {
    const i = (start + k) % n;
    const [nx, ny] = rightNormal(outline, i);
    return [outline[i][0] + nx * offset, outline[i][1] + ny * offset];
  });
}

/** The finish line: a segment across the track, `halfWidth` metres to each side of the outline. */
export function finishLine(outline: number[][], index: number | null | undefined, halfWidth = 14): number[][] | null {
  if (index == null || !outline.length) return null;
  const i = index % outline.length;
  const [nx, ny] = rightNormal(outline, i);
  const w = halfWidth * UNITS_PER_M;
  return [
    [outline[i][0] - nx * w, outline[i][1] - ny * w],
    [outline[i][0] + nx * w, outline[i][1] + ny * w],
  ];
}
