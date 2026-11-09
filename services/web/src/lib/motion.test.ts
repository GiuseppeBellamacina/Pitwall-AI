import { expect, test } from "bun:test";
import { Motion, STOP_HIDE_MS } from "./motion";

const sample = (driver: number, sec: number, x: number, y = 0) => ({
  driver_number: driver,
  date: new Date(Date.UTC(2024, 0, 1, 13, 0, sec)).toISOString(),
  x,
  y,
});

/** Replays a car moving 100 units per race second at 5x, in batches of 200 ms (= 1 race second), and draws every 20 ms. */
function drive(m: Motion, seconds: number) {
  const drawn: number[] = [];
  let wall = 1000;
  for (let batch = 0; batch < seconds; batch++) {
    m.push([sample(1, batch, batch * 100)], wall);
    for (let f = 0; f < 10; f++) {
      wall += 20;
      m.advance(wall);
      const p = m.at(1);
      if (p && batch >= 4) drawn.push(p.x);
    }
  }
  return drawn;
}

test("a car is drawn gliding between the samples, never jumping and never going back", () => {
  const drawn = drive(new Motion(), 14);
  const steps = drawn.slice(1).map((x, i) => x - drawn[i]);
  expect(Math.min(...steps)).toBeGreaterThanOrEqual(0); // never backwards
  expect(Math.max(...steps)).toBeLessThan(25); // 100 units per 200 ms is 10 per frame: no jump of a whole sample
  expect(drawn.filter((_, i) => i % 7 === 0).length).toBeGreaterThan(5);
});

test("the heading follows the direction of the segment and is unknown while the car is still", () => {
  const m = new Motion();
  m.push([sample(1, 0, 0, 0), sample(1, 1, 0, 100)], 1000); // moving up in F1 coordinates
  m.push([sample(1, 2, 0, 200)], 1200);
  for (let w = 1020; w < 1400; w += 20) m.advance(w);
  const p = m.at(1);
  expect(p?.heading).toBeCloseTo(Math.atan2(0, -100)); // F1 +y is world -z: heading pi
  const still = new Motion();
  still.push([sample(1, 0, 5, 5), sample(1, 1, 5, 5)], 1000);
  expect(still.at(1)?.heading ?? null).toBeNull();
});

test("a gap in the data (red flag) makes the drawing time catch up at once instead of chasing", () => {
  const m = new Motion();
  m.push([sample(1, 0, 0)], 1000);
  for (let w = 1020; w < 1600; w += 20) m.advance(w);
  m.push([sample(1, 3000, 9999)], 1600); // 50 minutes of race time skipped
  m.advance(1620);
  expect(m.at(1)?.x).toBe(9999);
});

test("unknown drivers have no position and reset forgets everything", () => {
  const m = new Motion();
  m.push([sample(1, 0, 1)], 1000);
  expect(m.at(7)).toBeNull();
  m.reset();
  expect(m.at(1)).toBeNull();
});

test("a car that stands still for two minutes of race time is retired; moving again, or a red flag, clears it", () => {
  const m = new Motion();
  const at = (sec: number, x: number) => sample(1, sec, x);
  m.push([at(0, 100), at(30, 100), at(60, 101), at(119, 100)], 1000);
  expect(m.stoppedFor(1)).toBe(119_000); // within 2 m of where it stopped
  expect(m.stoppedFor(1) > STOP_HIDE_MS).toBe(false);
  m.push([at(125, 100)], 1200);
  expect(m.stoppedFor(1) > STOP_HIDE_MS).toBe(true);
  m.push([at(130, 500)], 1400); // drives off
  expect(m.stoppedFor(1)).toBe(0);
  m.suspended = true; // red flag: the clock does not run
  m.push([at(300, 500), at(600, 500)], 1600);
  expect(m.stoppedFor(1)).toBe(0);
});

test("cars the server reports as retired are hidden at once after a reload, and come back if they move", () => {
  const m = new Motion();
  m.push([sample(11, 0, 100), sample(1, 0, 0)], 1000);
  m.assumeStopped([11, 99]); // 99 is unknown: ignored
  expect(m.stoppedFor(11)).toBeGreaterThan(STOP_HIDE_MS);
  expect(m.stoppedFor(1)).toBe(0);
  m.push([sample(11, 5, 900)], 1200); // it drives off after all
  expect(m.stoppedFor(11)).toBe(0);
});
