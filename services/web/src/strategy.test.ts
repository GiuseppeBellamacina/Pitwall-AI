import { expect, test } from "bun:test";
import type { Insight } from "./live";
import { battles, neutralization, pitSim, predictedOrder, raceLapsFor } from "./strategy";

const car = (n: number, pos: number, gap: number | null, interval: number | null, extra: Partial<Insight> = {}) =>
  ({ driver_number: n, pos, gap, interval, lap: 20, pace: 82, deg: 0, pits: 1, ...extra }) as Insight;
const ins = { 1: car(1, 1, 0, 0), 2: car(2, 2, 0.6, 0.6), 3: car(3, 3, 9, 8.4), 4: car(4, 4, 30, 21), 5: car(5, 5, null, null) };

test("battle radar: solo chi è entro 1s dall'auto davanti", () => {
  expect(battles(ins)).toEqual([{ attacker: 2, defender: 1, interval: 0.6 }]);
});

test("box ora: rientro dopo il pit loss", () => {
  const s = pitSim(ins, 1, 25)!; // 0 + 25 = 25 -> dietro al #3 (9), davanti al #4 (30)
  expect([s.pos, s.lost, s.ahead, s.gapAhead, s.behind, s.gapBehind]).toEqual([3, 2, 3, 16, 4, 5]);
  expect(pitSim(ins, 5, 25)).toBeNull(); // doppiato: niente stima
});

test("ordine previsto: chi deve ancora fermarsi perde il pit loss", () => {
  const p = predictedOrder({ ...ins, 1: car(1, 1, 0, 0, { pits: 0 }) }, 53, 25);
  expect(p.map((x) => x.driver_number)).toEqual([2, 3, 1, 4, 5]);
  expect(p.find((x) => x.driver_number === 1)!.delta).toBe(-2);
});

test("giri di gara", () => expect(raceLapsFor(5793)).toBe(53));

test("neutralizzazione da direzione gara", () => {
  expect(neutralization([{ message: "SAFETY CAR DEPLOYED" }])).toBe("sc");
  expect(neutralization([{ message: "VIRTUAL SAFETY CAR DEPLOYED" }, { message: "VIRTUAL SAFETY CAR ENDING" }])).toBeNull();
  expect(neutralization([{ message: "GREEN LIGHT - PIT EXIT OPEN" }, { message: "VIRTUAL SAFETY CAR DEPLOYED" }])).toBe("vsc");
});
