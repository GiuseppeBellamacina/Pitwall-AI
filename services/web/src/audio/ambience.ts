// Sound of the free camera: a bed of wind, and the engines of the cars nearest to the camera, placed in the stereo field,
// quieter with distance, with the Doppler effect as they pass.
import { distanceGain, doppler, nearest, pan, rpmFromSpeed } from "./model";
import { audioScene } from "./scene";
import { type Buses, EngineVoice, NoiseBed } from "./voices";

const VOICES = 4;

type Slot = { voice: EngineVoice; id: number | null; last: number };

export class TrackAmbience {
  private slots: Slot[];
  private wind: NoiseBed;

  constructor(ctx: AudioContext, buses: Buses, noise: AudioBuffer) {
    this.slots = Array.from({ length: VOICES }, () => ({ voice: new EngineVoice(ctx, buses.engines), id: null, last: Number.NaN }));
    this.wind = new NoiseBed(ctx, buses.effects, noise, "lowpass", 350);
  }

  /** Called every frame; `dt` in seconds, `level` 0..1 fades the free-camera sound in and out. */
  update(dt: number, level: number) {
    const { listener: l, cars, telemetry } = audioScene;
    this.wind.set(0.07 * level);
    if (level < 0.01) {
      for (const s of this.slots) s.voice.silence();
      return;
    }
    const held = this.slots.map((s) => s.id).filter((id): id is number => id != null);
    const chosen = nearest(cars, l.x, l.z, VOICES, held);
    // free the voices of cars that left the group, then hand them to the newcomers
    for (const s of this.slots) if (s.id != null && !chosen.includes(s.id)) s.id = null;
    for (const id of chosen) {
      if (this.slots.some((s) => s.id === id)) continue;
      const free = this.slots.find((s) => s.id == null);
      if (free) {
        free.id = id;
        free.last = Number.NaN;
      }
    }
    for (const s of this.slots) {
      const car = cars.find((c) => c.id === s.id);
      if (!car) {
        s.voice.silence();
        continue;
      }
      const d = Math.hypot(car.x - l.x, car.z - l.z);
      const closing = Number.isNaN(s.last) || dt <= 0 ? 0 : (d - s.last) / dt; // metres per second, negative when approaching
      s.last = d;
      const tele = telemetry[car.id];
      s.voice.set({
        rpm: tele?.rpm || rpmFromSpeed(tele?.speed ?? 0),
        load: (tele?.throttle ?? 40) / 100,
        level: 0.8 * level * distanceGain(d),
        pan: pan(car.x - l.x, car.z - l.z, l.rx, l.rz),
        pitch: doppler(closing),
      });
    }
  }

  stop() {
    for (const s of this.slots) s.voice.stop();
    this.wind.stop();
  }
}
