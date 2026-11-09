// The sound engine of the page: one AudioContext, started by a click (browsers do not allow sound before one).
import { TrackAmbience } from "./ambience";
import { chequered, lightOn, lightsOut } from "./cues";
import { clamp01 } from "./model";
import { OnboardSound } from "./onboard";
import { audioScene } from "./scene";
import { loadEngineModule, noiseBuffer } from "./voices";

const STALE_MS = 1000; // the 3D view stopped updating the scene (2D map, tab hidden): silence

class Sound {
  enabled = false;
  private starting = false;
  private ctx?: AudioContext;
  private master?: GainNode;
  private noise?: AudioBuffer;
  private onboard?: OnboardSound;
  private ambience?: TrackAmbience;
  private raf = 0;
  private mix = { follow: 0, free: 0 }; // cross-fade between the onboard and the free-camera sound
  private last = 0;

  /** Must be called from a click (the context is created before the first `await`, inside the click). Throws if the engine cannot be loaded. */
  async enable() {
    if (this.enabled || this.starting) return;
    this.starting = true;
    const ctx = new AudioContext();
    try {
      void ctx.resume();
      await loadEngineModule(ctx);
    } catch (e) {
      void ctx.close();
      this.starting = false;
      throw e;
    }
    this.ctx = ctx;
    this.master = ctx.createGain();
    this.master.gain.value = 0.6;
    this.master.connect(ctx.destination);
    this.noise = noiseBuffer(ctx);
    this.onboard = new OnboardSound(ctx, this.master, this.noise);
    this.ambience = new TrackAmbience(ctx, this.master, this.noise);
    this.enabled = true;
    this.starting = false;
    this.last = performance.now();
    this.raf = requestAnimationFrame(this.tick);
  }

  disable() {
    if (!this.enabled) return;
    cancelAnimationFrame(this.raf);
    this.onboard?.stop();
    this.ambience?.stop();
    void this.ctx?.close();
    this.enabled = false;
    this.ctx = this.master = this.noise = this.onboard = this.ambience = undefined;
    this.mix = { follow: 0, free: 0 };
  }

  private tick = (now: number) => {
    this.raf = requestAnimationFrame(this.tick);
    const dt = Math.min((now - this.last) / 1000, 0.1);
    this.last = now;
    const live = now - audioScene.at < STALE_MS;
    const following = live && audioScene.focus != null;
    const k = 1 - Math.exp(-dt * 4); // about a quarter of a second to cross-fade
    this.mix.follow += ((following ? 1 : 0) - this.mix.follow) * k;
    this.mix.free += ((live && !following ? 1 : 0) - this.mix.free) * k;
    this.onboard?.update(audioScene.focus != null ? audioScene.telemetry[audioScene.focus] : undefined, clamp01(this.mix.follow));
    this.ambience?.update(dt, clamp01(this.mix.free));
  };

  lightOn(n: number) {
    if (this.ctx && this.master) lightOn(this.ctx, this.master, n);
  }

  lightsOut() {
    if (this.ctx && this.master && this.noise) lightsOut(this.ctx, this.master, this.noise);
  }

  chequered() {
    if (this.ctx && this.master && this.noise) chequered(this.ctx, this.master, this.noise);
  }
}

export const sound = new Sound();
