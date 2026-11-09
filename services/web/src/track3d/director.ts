import * as THREE from "three";
import type { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CAR_SCALE } from "../scene/constants";
import type { Ground } from "../scene/ground";
import { onGround } from "../scene/ground";
import { nearestIndex } from "../scene/track";
import type { Scene } from "../types/scene";
import { SEQUENCE, SHOT_LABEL } from "./constants";
import type { Car, Props, Shot } from "./types";

/** The camera: free (orbit controls) or following a car, with a director that cycles shots in "auto" mode. */
export class CameraDirector {
  /** The shot on air (read by the fleet: the onboard camera hides the car's label). */
  shot: Shot = "chase";
  // director state: the shot's end time, sequence step, hard cut on the next frame, last shot told to the UI
  private shotUntil = 0;
  private step = 0;
  private cut = true;
  private told = "";
  private camPos = new THREE.Vector3();
  private look = new THREE.Vector3();
  private lookNow = new THREE.Vector3();
  private fwd = new THREE.Vector3();
  private side = new THREE.Vector3();
  private fixed = new THREE.Vector3();

  /** Fixed trackside camera spot at the next corner ahead of the car. */
  private tracksideFor(car: THREE.Vector3, sc: Scene | null, g: Ground) {
    if (!sc) return null;
    const o = sc.circuit.outline,
      n = o.length;
    const here = nearestIndex(o, car.x / g.S, -car.z / g.S);
    let best: { k: number; ahead: number } | null = null;
    for (const c of sc.circuit.corners) {
      const k = nearestIndex(o, c.x, c.y),
        ahead = (k - here + n) % n;
      if (ahead > 15 && (!best || ahead < best.ahead)) best = { k, ahead };
    }
    if (!best) return null;
    const a = o[best.k],
      b = o[(best.k + 3) % n];
    const p = onGround(g, a[0], a[1]),
      dir = onGround(g, b[0], b[1]).sub(p).setY(0).normalize();
    return p.add(dir.cross(new THREE.Vector3(0, 1, 0)).multiplyScalar(48)).setY(p.y + 11);
  }

  /** One frame: follows `focus` with the current shot, or hands the camera back to the orbit controls. */
  update(p: Props, focus: Car | undefined, now: number, dt: number, camera: THREE.PerspectiveCamera, controls: OrbitControls, g: Ground) {
    const { camPos, look, lookNow, fwd, side, fixed } = this;
    controls.enabled = !(p.follow && focus);
    if (!(p.follow && focus) && this.told) {
      this.told = "";
      this.cut = true;
      this.shotUntil = 0;
      p.onShot?.("");
    }
    if (!(p.follow && focus)) {
      controls.update();
      return;
    }
    const car = focus.obj.position,
      h = focus.obj.rotation.y;
    fwd.set(Math.sin(h), 0, Math.cos(h));
    side.set(Math.cos(h), 0, -Math.sin(h));
    if (p.camMode !== "auto") {
      if (this.shot !== p.camMode) {
        this.shot = p.camMode;
        this.cut = true;
      }
    } else if (now > this.shotUntil || (this.shot === "trackside" && fixed.distanceTo(car) > 280)) {
      this.shot = SEQUENCE[this.step++ % SEQUENCE.length];
      const spot = this.shot === "trackside" ? this.tracksideFor(car, p.scene, g) : null;
      if (this.shot === "trackside") {
        if (spot) fixed.copy(spot);
        else this.shot = "heli";
      }
      this.shotUntil = now + (this.shot === "trackside" ? 15000 : this.shot === "onboard" ? 7000 : 9000);
      this.cut = true;
    }
    if (this.told !== this.shot) {
      this.told = this.shot;
      p.onShot?.(SHOT_LABEL[this.shot]);
    }
    const shot = this.shot;
    const C = CAR_SCALE;
    switch (shot) {
      case "chase":
        camPos
          .copy(car)
          .addScaledVector(fwd, -32 * C)
          .setY(car.y + 12 * C);
        look.copy(car).addScaledVector(fwd, 12 * C);
        break;
      case "onboard":
        camPos
          .copy(car)
          .addScaledVector(fwd, 0.15 * C)
          .setY(car.y + 1.45 * C);
        look
          .copy(car)
          .addScaledVector(fwd, 30 * C)
          .setY(car.y - 0.2 * C + Math.tan(focus.obj.userData.tilt?.p ?? 0) * 30 * C);
        break; // the view follows the slope
      case "trackside":
        camPos.copy(fixed);
        look.copy(car);
        break;
      case "heli": {
        const a = now * 0.00012;
        camPos.set(car.x + Math.cos(a) * 150, car.y + 120, car.z + Math.sin(a) * 150);
        look.copy(car);
        break;
      }
      case "side":
        camPos
          .copy(car)
          .addScaledVector(side, 20 * C)
          .addScaledVector(fwd, -4 * C)
          .setY(car.y + 8 * C);
        look.copy(car).addScaledVector(fwd, 6 * C);
        break;
    }
    const clear = shot === "onboard" ? 0.5 : 5; // never below the terrain
    camPos.y = Math.max(camPos.y, g.height(camPos.x / g.S, -camPos.z / g.S) + clear);
    const rate = shot === "onboard" ? 25 : shot === "trackside" ? 50 : 3.5;
    // onboard is rigid on the car: smoothing would lag it behind at scaled size
    if (this.cut || shot === "onboard") {
      camera.position.copy(camPos);
      lookNow.copy(look);
      this.cut = false;
    } else {
      camera.position.lerp(camPos, 1 - Math.exp(-dt * rate));
      lookNow.lerp(look, 1 - Math.exp(-dt * 8));
    }
    camera.lookAt(lookNow);
    controls.target.copy(lookNow);
  }
}
