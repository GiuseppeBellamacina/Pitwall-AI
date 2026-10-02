import { expect, test } from "bun:test";
import { sunPosition } from "./sun";

test("sole a Monza durante il GP 2024 (15:00 locali): alto a sud-ovest", () => {
  const { azimuth, elevation } = sunPosition(new Date("2024-09-01T13:00:00Z"), 45.62, 9.28);
  expect(elevation / (Math.PI / 180)).toBeGreaterThan(38);
  expect(elevation / (Math.PI / 180)).toBeLessThan(48);
  expect(azimuth / (Math.PI / 180)).toBeGreaterThan(200);
  expect(azimuth / (Math.PI / 180)).toBeLessThan(240);
});

test("di notte il sole è sotto l'orizzonte", () => {
  expect(sunPosition(new Date("2024-09-01T23:00:00Z"), 45.62, 9.28).elevation).toBeLessThan(0);
});
