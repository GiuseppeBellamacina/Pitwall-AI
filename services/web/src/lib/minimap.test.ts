import { expect, test } from "bun:test";
import { finishLine, pitLanePoints } from "./minimap";

const straight = [
  [0, 0],
  [100, 0],
  [200, 0],
  [300, 0],
];

test("a pit lane on the right of the direction of travel is drawn at its mean offset on that side", () => {
  const lane = { finish: 1, side: 1 as const, inner: 10, outer: 20, start: 1, end: 2 };
  expect(pitLanePoints(straight, lane)).toEqual([
    [100, -150],
    [200, -150],
  ]); // travelling along +x, right is -y; 15 m = 150 units
  expect(pitLanePoints(straight, { ...lane, side: -1 })[0]).toEqual([100, 150]);
});

test("the lane may wrap around the end of the outline, and no data gives no line", () => {
  const lane = { finish: 0, side: 1 as const, inner: 10, outer: 20, start: 3, end: 1 };
  expect(pitLanePoints(straight, lane)).toHaveLength(3); // indices 3, 0, 1
  expect(pitLanePoints(straight, null)).toEqual([]);
  expect(pitLanePoints(straight, { finish: 2 })).toEqual([]);
});

test("the finish line crosses the track at the given index", () => {
  expect(finishLine(straight, 2, 10)).toEqual([
    [200, 100],
    [200, -100],
  ]);
  expect(finishLine(straight, null)).toBeNull();
});
