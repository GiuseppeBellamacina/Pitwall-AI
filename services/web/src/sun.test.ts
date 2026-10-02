import { expect, test } from "bun:test";
import { sunPosition } from "./sun";

test("sun at Monza during the 2024 GP (15:00 local): high in the south-west", () => {
  const { azimuth, elevation } = sunPosition(new Date("2024-09-01T13:00:00Z"), 45.62, 9.28);
  expect(elevation / (Math.PI / 180)).toBeGreaterThan(38);
  expect(elevation / (Math.PI / 180)).toBeLessThan(48);
  expect(azimuth / (Math.PI / 180)).toBeGreaterThan(200);
  expect(azimuth / (Math.PI / 180)).toBeLessThan(240);
});

test("at night the sun is below the horizon", () => {
  expect(sunPosition(new Date("2024-09-01T23:00:00Z"), 45.62, 9.28).elevation).toBeLessThan(0);
});
