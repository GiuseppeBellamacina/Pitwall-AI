import { expect, test } from "bun:test";
import { Ghosts } from "../src/state/ghost";

/** Feeds a straight-line lap (x = speed * s) sampled every 0.27 s up to `until` seconds. */
const lap = (g: Ghosts, n: number, start: number, speed: number, until: number) => {
  for (let s = 0; s <= until; s += 0.27) g.addLocation(n, start + s * 1000, s * speed, 0);
};

test("stores the best lap and returns ghost and delta", () => {
  const g = new Ghosts();
  lap(g, 16, 0, 100, 90);
  g.addLap(16, 0, 90, false); // best = 90 s
  expect(g.drivers()).toEqual([16]);
  lap(g, 16, 90_000, 90, 45); // slower current lap (90 units/s), after 45 s
  const p = g.position(16)!;
  expect(p.x).toBeCloseTo(4500, -2); // after 45 s the ghost is at x=4500
  expect(p.delta).toBeGreaterThan(4); // car at x≈4050: the best passed there at 40.5 s -> +4.5 s
});

test("no best from pit-out or slower laps", () => {
  const g = new Ghosts();
  lap(g, 1, 0, 100, 90);
  g.addLap(1, 0, 90, true);
  expect(g.drivers()).toEqual([]);
  g.addLap(1, 0, 90, false);
  lap(g, 1, 90_000, 100, 95);
  g.addLap(1, 90_000, 95, false); // slower: the 90 s best is kept
  lap(g, 1, 185_000, 100, 30);
  expect(g.position(1)!.delta).toBeCloseTo(0, 0); // same pace as the best -> delta ~0
});

test("a ghost point can be computed for any sample of the car and carries its race time", () => {
  const g = new Ghosts();
  lap(g, 16, 0, 100, 90);
  g.addLap(16, 0, 90, false);
  g.addLocation(16, 110_000, 2000, 0); // 20 s into the lap that started at 90 s: the best lap was at x = 2000 then
  g.addLocation(16, 130_000, 4000, 0);
  expect(g.position(16, { t: 110_000, x: 2000, y: 0 })?.t).toBe(110_000);
  expect(g.position(16, { t: 130_000, x: 4000, y: 0 })?.t).toBe(130_000);
  expect(g.position(16)?.t).toBe(130_000); // default: the latest sample, as before
});
