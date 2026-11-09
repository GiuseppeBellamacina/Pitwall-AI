import { expect, test } from "bun:test";
import { EngineModel, firingFrequency } from "../../public/engine-worklet.js";

const SR = 48000;

function render(rpm: number, load: number, seconds = 1, seed = 1) {
  const m = new EngineModel(SR, seed);
  const out = new Float32Array(SR * seconds);
  m.render(out, rpm, load);
  return out.slice(SR / 4); // skip the first quarter second: the pipes are still filling
}

/** Magnitude of one frequency in the signal (Goertzel). */
function power(x: Float32Array, hz: number) {
  const w = (2 * Math.PI * hz) / SR;
  let re = 0,
    im = 0;
  for (let i = 0; i < x.length; i++) {
    re += x[i] * Math.cos(w * i);
    im += x[i] * Math.sin(w * i);
  }
  return Math.hypot(re, im) / x.length;
}

const rms = (x: Float32Array) => Math.sqrt(x.reduce((s, v) => s + v * v, 0) / x.length);

test("the voice stays bounded and finite at any rpm and throttle", () => {
  for (const rpm of [0, 3000, 9000, 15000, 40000])
    for (const load of [0, 0.5, 1]) {
      const x = render(rpm, load);
      expect(x.every((v) => Number.isFinite(v) && Math.abs(v) <= 1)).toBe(true);
    }
});

test("the pitch follows the rpm: energy at the firing frequency and its harmonics, little in between", () => {
  for (const rpm of [6000, 9000, 12000]) {
    const fire = firingFrequency(rpm);
    const x = render(rpm, 1);
    const harmonics = (power(x, fire) + power(x, 2 * fire) + power(x, 3 * fire)) / 3;
    const between = (power(x, 1.5 * fire) + power(x, 2.5 * fire) + power(x, 3.5 * fire)) / 3;
    expect(harmonics).toBeGreaterThan(2 * between);
  }
});

test("with bend the note moves: lower at low rpm, higher at high rpm than the fixed ratio, and stays bounded", () => {
  const run = (rpm: number, bend: number) => {
    const m = new EngineModel(SR, 1);
    const out = new Float32Array(SR);
    for (let i = 0; i < 20; i++) m.render(out.subarray(0, 2400), rpm, 1, 0.6, 0.68, bend); // let the smoothing settle
    m.render(out, rpm, 1, 0.6, 0.68, bend);
    return out;
  };
  for (const [rpm, factor] of [
    [4000, 0.886],
    [12000, 1.375],
  ]) {
    const bent = run(rpm, 1);
    expect(bent.every((v) => Number.isFinite(v) && Math.abs(v) <= 1)).toBe(true);
    const hz = firingFrequency(rpm, 6, 0.68 * factor); // where the bent note should sit
    expect(power(bent, hz)).toBeGreaterThan(1.5 * power(run(rpm, 0), hz));
  }
});

test("it is louder on the throttle than off it, and never a perfectly regular tone", () => {
  expect(rms(render(9000, 1))).toBeGreaterThan(1.5 * rms(render(9000, 0.1)));
  const a = render(9000, 1, 1, 1),
    b = render(9000, 1, 1, 2);
  expect(a.some((v, i) => v !== b[i])).toBe(true); // another engine, another luck
  expect(render(9000, 1, 1, 1)).toEqual(a); // the same seed gives the same engine
});
