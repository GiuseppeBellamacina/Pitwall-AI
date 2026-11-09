// The building blocks of the sounds: an engine voice and looping noise, made with Web Audio (no sample files).

/** Looping white noise, shared by wind, tyres and crowd. */
export function noiseBuffer(ctx: AudioContext) {
  const buf = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
  const data = buf.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  return buf;
}

/** Noise through a filter and a gain, always running: the caller only moves the level and the cutoff. */
export class NoiseBed {
  private filter: BiquadFilterNode;
  private gain: GainNode;
  private src: AudioBufferSourceNode;

  constructor(ctx: AudioContext, dest: AudioNode, noise: AudioBuffer, type: BiquadFilterType, freq: number, q = 0.7) {
    this.src = ctx.createBufferSource();
    this.src.buffer = noise;
    this.src.loop = true;
    this.filter = ctx.createBiquadFilter();
    this.filter.type = type;
    this.filter.frequency.value = freq;
    this.filter.Q.value = q;
    this.gain = ctx.createGain();
    this.gain.gain.value = 0;
    this.src.connect(this.filter).connect(this.gain).connect(dest);
    this.src.start();
  }

  set(level: number, freq?: number) {
    const t = this.gain.context.currentTime;
    this.gain.gain.setTargetAtTime(level, t, 0.08);
    if (freq != null) this.filter.frequency.setTargetAtTime(freq, t, 0.08);
  }

  stop() {
    this.src.stop();
    this.gain.disconnect();
  }
}

/** The volume groups the user sets: every sound goes to one of them, and they all go to the master. */
export type Buses = { engines: AudioNode; effects: AudioNode };

export type EngineState = { rpm: number; load: number; level: number; pan?: number; pitch?: number };

/** Loads the engine model into the audio thread (once per AudioContext). The file is served as it is, from `public/`. */
export async function loadEngineModule(ctx: AudioContext) {
  await ctx.audioWorklet.addModule("/engine-worklet.js");
}

let seed = 0;

/** One engine: the model of `public/engine-worklet.js` (firing pulses through exhaust pipes), then level and stereo position. */
export class EngineVoice {
  private node: AudioWorkletNode;
  private rpm: AudioParam;
  private load: AudioParam;
  private amp: GainNode;
  private panner: StereoPannerNode;
  private duckUntil = 0;

  constructor(
    private ctx: AudioContext,
    dest: AudioNode,
  ) {
    // every voice is the same engine with its own random firing strengths: two cars never sound alike
    this.node = new AudioWorkletNode(ctx, "engine", { numberOfInputs: 0, outputChannelCount: [1], processorOptions: { seed: ++seed } });
    const params = this.node.parameters as unknown as Map<string, AudioParam>; // the DOM typings of AudioParamMap lack `get`
    this.rpm = params.get("rpm")!;
    this.load = params.get("load")!;
    this.amp = ctx.createGain();
    this.amp.gain.value = 0;
    this.panner = ctx.createStereoPanner();
    this.node.connect(this.amp).connect(this.panner).connect(dest);
  }

  /** A short lift of the engine, as at a gear change. */
  duck(ms = 90) {
    this.duckUntil = this.ctx.currentTime + ms / 1000;
  }

  set({ rpm, load, level, pan = 0, pitch = 1 }: EngineState) {
    const t = this.ctx.currentTime;
    this.rpm.setTargetAtTime(rpm * pitch, t, 0.05);
    this.load.setTargetAtTime(load, t, 0.05);
    this.amp.gain.setTargetAtTime(level * (t < this.duckUntil ? 0.35 : 1), t, 0.05);
    this.panner.pan.setTargetAtTime(pan, t, 0.1);
  }

  silence() {
    this.amp.gain.setTargetAtTime(0, this.ctx.currentTime, 0.1);
  }

  stop() {
    this.node.disconnect();
    this.panner.disconnect();
  }
}
