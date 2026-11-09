// Sound of the followed car, from its telemetry: engine (rpm, throttle), gear changes, tyre squeal under braking, wind.
import type { Telemetry } from "../types/race";
import { brakeSqueal, rpmFromSpeed, windLevel } from "./model";
import { type Buses, EngineVoice, NoiseBed } from "./voices";

export class OnboardSound {
  private engine: EngineVoice;
  private squeal: NoiseBed;
  private wind: NoiseBed;
  private gear: number | null = null;

  constructor(ctx: AudioContext, buses: Buses, noise: AudioBuffer) {
    this.engine = new EngineVoice(ctx, buses.engines);
    this.squeal = new NoiseBed(ctx, buses.effects, noise, "bandpass", 1600, 6);
    this.wind = new NoiseBed(ctx, buses.effects, noise, "lowpass", 500);
  }

  /** Called every frame with the latest telemetry of the followed driver (`level` 0..1 fades the whole thing in and out). */
  update(t: Telemetry | undefined, level: number) {
    if (!t || level < 0.01) {
      this.engine.silence();
      this.squeal.set(0);
      this.wind.set(0);
      this.gear = null;
      return;
    }
    if (this.gear != null && t.n_gear !== this.gear) this.engine.duck(); // a gear change: the engine lifts for a moment
    this.gear = t.n_gear;
    this.engine.set({ rpm: t.rpm || rpmFromSpeed(t.speed), load: t.throttle / 100, level: 0.5 * level });
    this.squeal.set(0.22 * brakeSqueal(t.brake, t.speed) * level, 1400 + t.speed * 6);
    this.wind.set(0.3 * windLevel(t.speed) * level, 400 + t.speed * 8);
  }

  stop() {
    this.engine.stop();
    this.squeal.stop();
    this.wind.stop();
  }
}
