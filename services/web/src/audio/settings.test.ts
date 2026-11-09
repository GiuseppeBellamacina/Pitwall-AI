import { expect, test } from "bun:test";
import { onVolumes, setVolume, volumes } from "./settings";

test("volumes are clamped to 0..1 and listeners are told", () => {
  let calls = 0;
  const off = onVolumes(() => calls++);
  setVolume("engines", 3);
  expect(volumes.engines).toBe(1);
  setVolume("engines", -1);
  expect(volumes.engines).toBe(0);
  off();
  setVolume("engines", 0.5);
  expect(calls).toBe(2);
});
