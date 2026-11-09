import { expect, test } from "bun:test";
import { CAR } from "../scene/car";
import type { Insight } from "../types/race";
import { fillPositions, findBattles, neutralization, pitSim, predictedOrder, redFlag } from "./strategy";

const car = (n: number, pos: number, gap: number | null, interval: number | null, extra: Partial<Insight> = {}) =>
  ({ driver_number: n, pos, gap, interval, lap: 20, pace: 82, deg: 0, pits: 1, ...extra }) as Insight;
const ins = { 1: car(1, 1, 0, 0), 2: car(2, 2, 0.6, 0.6), 3: car(3, 3, 9, 8.4), 4: car(4, 4, 30, 21), 5: car(5, 5, null, null) };

test("battle radar: only cars within 1 s of the car ahead", () => {
  expect(findBattles(ins)).toEqual([{ attacker: 2, defender: 1, interval: 0.6 }]);
});

test("pit now: rejoin position after the pit loss", () => {
  const s = pitSim(ins, 1, 25)!; // 0 + 25 = 25 -> behind #3 (9), ahead of #4 (30)
  expect([s.pos, s.lost, s.ahead, s.gapAhead, s.behind, s.gapBehind]).toEqual([3, 2, 3, 16, 4, 5]);
  expect(pitSim(ins, 5, 25)).toBeNull(); // lapped: no estimate
});

test("predicted order: drivers yet to pit lose the pit loss", () => {
  const p = predictedOrder({ ...ins, 1: car(1, 1, 0, 0, { pits: 0 }) }, 53, 25);
  expect(p.map((x) => x.driver_number)).toEqual([2, 3, 1, 4, 5]);
  expect(p.find((x) => x.driver_number === 1)!.delta).toBe(-2);
});

test("neutralization from race control", () => {
  expect(neutralization([{ message: "SAFETY CAR DEPLOYED" }])).toBe("sc");
  expect(neutralization([{ message: "VIRTUAL SAFETY CAR DEPLOYED" }, { message: "VIRTUAL SAFETY CAR ENDING" }])).toBeNull();
  expect(neutralization([{ message: "GREEN LIGHT - PIT EXIT OPEN" }, { message: "VIRTUAL SAFETY CAR DEPLOYED" }])).toBe("vsc");
});

test("red flag: from RED FLAG to the restart", () => {
  const rc = (...m: string[]) => m.map((message) => ({ message }));
  expect(redFlag(rc("SESSION STARTED", "RED FLAG", "ORDER FOR RESTART: 16, 81"))).toBe(true);
  expect(redFlag(rc("RED FLAG", "SESSION STARTED", "STANDING START"))).toBe(false);
});

test("leaders whose position never arrived get the free places, by gap", () => {
  const ins: any = {
    16: { driver_number: 16, gap: 0 }, // no pos: leader
    81: { driver_number: 81, gap: 5.2 }, // no pos: second
    55: { driver_number: 55, pos: 3, gap: 8 },
    4: { driver_number: 4, pos: 4, gap: 9 },
  };
  const out = fillPositions(ins);
  expect([16, 81, 55, 4].map((n) => out[n].pos)).toEqual([1, 2, 3, 4]);
  expect(out[55]).toBe(ins[55]); // those who have a position are untouched
  expect(fillPositions({ 1: { driver_number: 1, pos: 1 } as any })).toBeTruthy();
});
