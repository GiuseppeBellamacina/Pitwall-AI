// What the audio needs to know about the 3D view, written by the render loop and read by the sound engine (they run apart).
import type { Telemetry } from "../types/race";

export type AudioCar = { id: number; x: number; z: number }; // world metres

export const audioScene = {
  at: 0, // performance.now() of the last update: stale = the 3D view is not on screen
  listener: { x: 0, z: 0, rx: 1, rz: 0 }, // camera position and its right-hand direction on the ground
  cars: [] as AudioCar[],
  focus: null as number | null, // the driver the camera follows, null with the free camera
  telemetry: {} as Record<number, Telemetry>,
};
