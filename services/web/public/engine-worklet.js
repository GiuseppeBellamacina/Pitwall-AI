// Engine voice for the sound effects, run in an AudioWorklet (plain JS: the browser loads this file as it is).
//
// A small physically informed model in the spirit of Baldan et al., "Physically informed car engine sound synthesis for virtual and
// augmented environments" (2015), the model behind open-source engine sound generators:
//  - every cylinder fires once per two crankshaft turns; each firing is a short decaying pulse plus a burst of combustion noise,
//    with a slightly different strength for each cylinder and a little jitter in its timing (a perfectly regular train sounds like a synth);
//  - the pulses travel through exhaust pipes of different lengths: delay lines with an inverted, low-passed reflection at the open end.
//    They give the engine its fixed resonances (the "voice" that does not move with the rpm), which stacked oscillators lack;
//  - off the throttle at high rpm the unburnt fuel burbles and pops.
// The model is a plain class (`EngineModel`) so that it can be tested outside the browser.

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/** Small seeded random numbers: every voice is the same engine with its own luck, and tests are repeatable. */
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const CYLINDER_GAIN = [1, 0.62, 0.92, 0.7, 1.05, 0.55]; // no two cylinders are alike: the unevenness is the growl under the note
const PIPE_ROUND_TRIP_M = [1.1, 1.45, 1.9]; // exhaust lengths (there and back), metres: resonances low in the spectrum
export const DEFAULT_PITCH = 0.68; // the note is tuned down from the firing frequency: at the real pitch the model whines like a vacuum cleaner
export const DEFAULT_TONE = 0.6; // 0 dull and distant .. 1 bright and close
export const DEFAULT_BEND = 0.6; // how much the note follows rpm and throttle: 0 fixed ratio .. 1 wide swing

/** Firings per second of the model: three per turn for a V6, tuned by PITCH. */
export const firingFrequency = (rpm, cylinders = 6, pitch = DEFAULT_PITCH) => ((clamp(rpm, 1500, 16000) / 60) * cylinders * pitch) / 2;
const SPEED_OF_SOUND = 343;
const BUFFER = 1024; // power of two, longer than the longest pipe at 96 kHz

export class EngineModel {
  constructor(sampleRate, seed = 1, cylinders = 6) {
    this.sr = sampleRate;
    this.cylinders = cylinders;
    this.rand = mulberry32(seed);
    this.phase = 0; // 0..1 between two firings
    this.cylinder = 0;
    this.jitter = 1;
    this.bendNow = 1;
    this.pulse = 0; // the decaying pulse of the last firing
    this.burst = 0; // the burst of noise of the last firing
    this.body = 0; // low-pass state: the car body and the distance eat the highs
    this.dcIn = 0;
    this.dcOut = 0;
    this.pipes = PIPE_ROUND_TRIP_M.map((m) => ({
      buf: new Float32Array(BUFFER),
      write: 0,
      delay: Math.round((sampleRate * m) / SPEED_OF_SOUND),
      lp: 0,
    }));
  }

  /** One firing: strength by cylinder, by throttle and by chance. */
  fire(rpm, load) {
    this.cylinder = (this.cylinder + 1) % this.cylinders;
    const a = (0.7 + 0.6 * this.rand()) * (0.35 + 0.65 * load) * CYLINDER_GAIN[this.cylinder % CYLINDER_GAIN.length];
    this.pulse = a * 1.2;
    this.burst = a * 0.22 * (0.3 + load);
    // off the throttle at speed: the pops of an F1 engine on the overrun
    if (load < 0.15 && rpm > 6000 && this.rand() < 0.07) this.burst += 0.9 * (0.5 + this.rand());
    this.jitter = 1 + (this.rand() - 0.5) * 0.04;
  }

  /** Fills `out` with the next samples at `rpm` and `load` (throttle, 0..1); `pitch` tunes the note, `tone` the brightness. */
  render(out, rpm, load, tone = DEFAULT_TONE, pitch = DEFAULT_PITCH, bend = 0) {
    const r = clamp(rpm, 1500, 16000);
    // dynamic pitch: the note is lower at low rpm and off the throttle, higher at high rpm and on it (1 at mid rpm, 80% throttle)
    const rpmN = clamp((r - 3000) / 9000, 0, 1);
    const target = 1 + clamp(bend, 0, 1) * ((0.75 + 0.5 * rpmN) * (0.9 + 0.2 * clamp(load, 0, 1)) - 1.0);
    this.bendNow += 0.15 * (target - this.bendNow); // smoothed per block: no zipper noise
    const fire = firingFrequency(r, this.cylinders, pitch * this.bendNow);
    const step = fire / this.sr;
    const pulseDecay = Math.exp(-1 / (this.sr * (0.3 / fire))); // the pulse is as wide as a fraction of the firing period
    const burstDecay = Math.exp(-1 / (this.sr * 0.0025));
    const open = clamp(0.2 + load * 0.5 + r / 22000, 0, 1); // how much of the highs reach the listener
    const alpha = 0.05 + (0.08 + 0.55 * clamp(tone, 0, 1)) * open * open; // the cutoff of the body and the distance: they eat the whine
    const mask = BUFFER - 1;
    for (let i = 0; i < out.length; i++) {
      this.phase += step * this.jitter;
      if (this.phase >= 1) {
        this.phase -= 1;
        this.fire(r, load);
      }
      const x = this.pulse + (this.rand() * 2 - 1) * this.burst;
      this.pulse *= pulseDecay;
      this.burst *= burstDecay;
      let y = 0;
      for (const p of this.pipes) {
        const echo = p.buf[(p.write - p.delay) & mask];
        p.lp += 0.55 * (echo - p.lp); // the pipe absorbs the highs at every round trip
        const v = x - 0.42 * p.lp; // the open end reflects the pressure upside down
        p.buf[p.write] = v;
        p.write = (p.write + 1) & mask;
        y += v / this.pipes.length;
      }
      this.body += alpha * (y - this.body);
      const o = this.body - this.dcIn + 0.995 * this.dcOut; // remove the DC the pulses carry
      this.dcIn = this.body;
      this.dcOut = o;
      out[i] = Math.tanh(o * 1.6) * 0.9;
    }
  }
}

// In a browser worklet these exist; under a test runner they do not and the processor is simply not registered.
const Base = typeof AudioWorkletProcessor === "undefined" ? class {} : AudioWorkletProcessor;

class EngineProcessor extends Base {
  static get parameterDescriptors() {
    return [
      { name: "rpm", defaultValue: 4000, minValue: 0, maxValue: 30000, automationRate: "k-rate" },
      { name: "load", defaultValue: 0.3, minValue: 0, maxValue: 1, automationRate: "k-rate" },
      { name: "tone", defaultValue: DEFAULT_TONE, minValue: 0, maxValue: 1, automationRate: "k-rate" },
      { name: "pitch", defaultValue: DEFAULT_PITCH, minValue: 0.3, maxValue: 1.2, automationRate: "k-rate" },
      { name: "bend", defaultValue: DEFAULT_BEND, minValue: 0, maxValue: 1, automationRate: "k-rate" },
    ];
  }

  constructor(options) {
    super();
    this.model = new EngineModel(sampleRate, options?.processorOptions?.seed ?? 1);
  }

  process(_inputs, outputs, parameters) {
    this.model.render(outputs[0][0], parameters.rpm[0], parameters.load[0], parameters.tone[0], parameters.pitch[0], parameters.bend[0]);
    return true;
  }
}

if (typeof registerProcessor === "function") registerProcessor("engine", EngineProcessor);
