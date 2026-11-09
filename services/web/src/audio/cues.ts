// One-off sounds: start lights, lights out, chequered flag.

function tone(ctx: AudioContext, dest: AudioNode, freq: number, start: number, length: number, type: OscillatorType, peak: number) {
  const o = ctx.createOscillator();
  o.type = type;
  o.frequency.value = freq;
  const g = ctx.createGain();
  g.gain.setValueAtTime(0, start);
  g.gain.linearRampToValueAtTime(peak, start + 0.01);
  g.gain.exponentialRampToValueAtTime(0.0001, start + length);
  o.connect(g).connect(dest);
  o.start(start);
  o.stop(start + length + 0.05);
}

/** One red light comes on: a short beep, a little higher each time. */
export function lightOn(ctx: AudioContext, dest: AudioNode, n: number) {
  tone(ctx, dest, 660 + n * 40, ctx.currentTime, 0.22, "square", 0.18);
}

/** Lights out: the field launches, a rising roar (a sweep and a burst of noise). */
export function lightsOut(ctx: AudioContext, dest: AudioNode, noise: AudioBuffer) {
  const t = ctx.currentTime;
  const o = ctx.createOscillator();
  o.type = "sawtooth";
  o.frequency.setValueAtTime(180, t);
  o.frequency.exponentialRampToValueAtTime(760, t + 1.6);
  const f = ctx.createBiquadFilter();
  f.type = "lowpass";
  f.frequency.setValueAtTime(500, t);
  f.frequency.exponentialRampToValueAtTime(5000, t + 1.4);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0, t);
  g.gain.linearRampToValueAtTime(0.4, t + 0.25);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 2.4);
  o.connect(f).connect(g).connect(dest);
  o.start(t);
  o.stop(t + 2.5);
  const n = ctx.createBufferSource();
  n.buffer = noise;
  const ng = ctx.createGain();
  ng.gain.setValueAtTime(0.3, t);
  ng.gain.exponentialRampToValueAtTime(0.0001, t + 1.2);
  n.connect(ng).connect(dest);
  n.start(t);
  n.stop(t + 1.3);
}

/** Chequered flag: a short fanfare over a swell of crowd noise. */
export function chequered(ctx: AudioContext, dest: AudioNode, noise: AudioBuffer) {
  const t = ctx.currentTime;
  [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => {
    tone(ctx, dest, f, t + i * 0.16, i === 3 ? 1.1 : 0.3, "triangle", 0.22);
  });
  const n = ctx.createBufferSource();
  n.buffer = noise;
  const bp = ctx.createBiquadFilter();
  bp.type = "bandpass";
  bp.frequency.value = 1500;
  bp.Q.value = 0.5;
  const g = ctx.createGain();
  g.gain.setValueAtTime(0, t);
  g.gain.linearRampToValueAtTime(0.18, t + 0.8);
  g.gain.exponentialRampToValueAtTime(0.0001, t + 3.5);
  n.connect(bp).connect(g).connect(dest);
  n.start(t);
  n.stop(t + 3.6);
}
