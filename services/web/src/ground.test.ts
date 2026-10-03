import { expect, test } from "bun:test";
import { ground } from "./scene3d";

// hillside: terrain rises 10 m per grid column along x; a straight road runs along y
const heights = Array.from({ length: 9 }, (_, k) => (k % 3) * 10);
const scene: any = {
  circuit: { outline: Array.from({ length: 40 }, (_, i) => [1000, i * 50]) },
  geo: { scale: 0.1, elev: 1, terrain: { minX: 0, maxX: 2000, minY: 0, maxY: 2000, cols: 3, rows: 3, heights } },
};

test("the road is level across its width, the terrain far away is untouched", () => {
  const g = ground(scene);
  const left = g.height(1000 - 50, 1000), right = g.height(1000 + 50, 1000); // +-5 m from the centre
  expect(Math.abs(left - right)).toBeLessThan(1e-6);
  expect(g.height(0, 1000)).toBe(0);      // hill foot, outside the fade
  expect(g.height(2000, 1000)).toBe(20);  // hill top
});
