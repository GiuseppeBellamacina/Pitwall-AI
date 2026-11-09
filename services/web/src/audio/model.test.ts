import { expect, test } from "bun:test";
import { brakeSqueal, distanceGain, doppler, nearest, pan, rpmFromSpeed, windLevel } from "./model";

test("without rpm in the telemetry the engine speed follows the car speed", () => {
  expect(rpmFromSpeed(0)).toBeLessThan(rpmFromSpeed(300));
  expect(rpmFromSpeed(1000)).toBe(rpmFromSpeed(340)); // capped
});

test("tyres squeal only when braking at speed, wind grows with speed", () => {
  expect(brakeSqueal(0, 300)).toBe(0);
  expect(brakeSqueal(100, 40)).toBe(0);
  expect(brakeSqueal(100, 260)).toBe(1);
  expect(windLevel(0)).toBe(0);
  expect(windLevel(330)).toBe(1);
  expect(windLevel(165)).toBeCloseTo(0.25);
});

test("cars get quieter with distance and are silent far away", () => {
  expect(distanceGain(0)).toBeGreaterThan(distanceGain(40));
  expect(distanceGain(40)).toBeGreaterThan(distanceGain(300));
  expect(distanceGain(700)).toBe(0);
  expect(distanceGain(1500)).toBe(0);
});

test("an approaching car sounds higher, a receding one lower", () => {
  expect(doppler(-60)).toBeGreaterThan(1);
  expect(doppler(60)).toBeLessThan(1);
  expect(doppler(0)).toBe(1);
});

test("a car on the right is panned right, behind is centred", () => {
  expect(pan(50, 0, 1, 0)).toBe(1);
  expect(pan(-50, 0, 1, 0)).toBe(-1);
  expect(pan(0, 50, 1, 0)).toBe(0);
  expect(pan(0.1, 0.1, 1, 0)).toBe(0); // on top of the listener
});

test("the nearest cars keep their voice until they are clearly out of the group", () => {
  const cars = [1, 2, 3, 4, 5, 6].map((id) => ({ id, x: id * 10, z: 0 }));
  expect(nearest(cars, 0, 0, 2, [])).toEqual([1, 2]);
  expect(nearest(cars, 21, 0, 2, [1, 2])).toEqual([1, 2]); // 2 is now 1 m away and 3 is 9 m away, but 1 (20 m) is still inside n + 2
  expect(nearest(cars, 60, 0, 2, [1, 2])).toEqual([6, 5]); // the group moved far away: new voices
});
