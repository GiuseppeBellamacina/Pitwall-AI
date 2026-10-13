import { expect, test } from "bun:test";
import * as THREE from "three";
import { ground, tilt } from "./scene3d";

// hillside: terrain rises 10 m per grid column along x; a straight road runs along y
const heights = Array.from({ length: 9 }, (_, k) => (k % 3) * 10);
const scene: any = {
  circuit: { outline: Array.from({ length: 40 }, (_, i) => [1000, i * 50]) },
  geo: { scale: 0.1, elev: 1, terrain: { minX: 0, maxX: 2000, minY: 0, maxY: 2000, cols: 3, rows: 3, heights } },
};

test("the road is level across its width, the terrain far away is untouched", () => {
  const g = ground(scene);
  const left = g.height(1000 - 50, 1000),
    right = g.height(1000 + 50, 1000); // +-5 m from the centre
  expect(Math.abs(left - right)).toBeLessThan(1e-6);
  expect(g.height(0, 1000)).toBe(0); // hill foot, outside the fade
  expect(g.height(2000, 1000)).toBe(20); // hill top
});

test("a car heading uphill pitches nose up, across a slope it rolls", () => {
  const g = ground(scene);
  const up = new THREE.Group(); // terrain rises along +x (10 m per 100 m world): heading +x = uphill
  up.position.set(50, 0, -50);
  up.rotation.y = Math.PI / 2;
  tilt(up, g, 1);
  expect(-up.rotation.x).toBeCloseTo(Math.atan(0.1), 2);
  expect(Math.abs(up.rotation.z)).toBeLessThan(1e-6);
  const across = new THREE.Group(); // heading +z: the slope is on the car's side
  across.position.set(50, 0, -50);
  tilt(across, g, 1);
  expect(Math.abs(across.rotation.z)).toBeCloseTo(Math.atan(0.1), 2);
  expect(Math.abs(across.rotation.x)).toBeLessThan(1e-6);
});
