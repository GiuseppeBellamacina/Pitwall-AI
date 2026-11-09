import * as THREE from "three";
import type { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { sunPosition } from "../lib/sun";
import { makeRain } from "../scene/nature";
import { DAY, DUSK, NIGHT } from "./constants";
import type { Props } from "./types";

/** Sky, fog, sun, ambient light and rain, driven by the event time and place and by the weather. */
export class Sky {
  private hemi = new THREE.HemisphereLight("#dfe8f2", "#4a5a3a", 1.2);
  private sun = new THREE.DirectionalLight("#fff4e0", 2);
  private rain = makeRain();
  private sunDir = new THREE.Vector3();
  private sunAt = 0;

  constructor(private scene: THREE.Scene) {
    scene.background = DAY.clone();
    scene.fog = new THREE.Fog(DAY.clone(), 2500, 9000);
    this.sun.castShadow = true;
    this.sun.shadow.mapSize.set(2048, 2048);
    Object.assign(this.sun.shadow.camera, { left: -350, right: 350, top: 350, bottom: -350, near: 1, far: 3000 });
    scene.add(this.hemi, this.sun, this.sun.target);
    scene.add(this.rain);
  }

  /** One frame: the sun is recomputed once per second, the light follows the camera target, the rain falls. */
  update(p: Props, now: number, dt: number, controls: OrbitControls, lamp: THREE.MeshStandardMaterial | undefined) {
    const { scene, sun, hemi, rain, sunDir } = this;
    // sun from event time + location, once per second
    if (now - this.sunAt > 1000) {
      this.sunAt = now;
      const geo = p.scene?.geo;
      let el = 0.8,
        az = 3.6;
      if (geo && p.weather?.date) ({ elevation: el, azimuth: az } = sunPosition(new Date(p.weather.date), geo.lat, geo.lon));
      const e = geo?.east ?? [1, 0],
        n = geo?.north ?? [0, 1];
      const dx = Math.sin(az) * e[0] + Math.cos(az) * n[0],
        dy = Math.sin(az) * e[1] + Math.cos(az) * n[1];
      sunDir.set(Math.cos(el) * dx, Math.sin(el), -Math.cos(el) * dy).normalize();
      const day = THREE.MathUtils.clamp(el / 0.35, 0, 1);
      const sky = (scene.background as THREE.Color)
        .copy(NIGHT)
        .lerp(DUSK, THREE.MathUtils.clamp(el / 0.1 + 1, 0, 1))
        .lerp(DAY, day);
      if (p.weather?.rainfall) sky.lerp(new THREE.Color("#6b7480"), 0.6);
      (scene.fog as THREE.Fog).color.copy(sky);
      sun.intensity = el > 0 ? 0.6 + 1.8 * day * (p.weather?.rainfall ? 0.4 : 1) : 0;
      hemi.intensity = 0.25 + 0.95 * day;
      rain.visible = !!p.weather?.rainfall;
      if (lamp) lamp.emissiveIntensity = 2.5 * (1 - day); // lamps come on at dusk
    }
    sun.target.position.copy(controls.target);
    sun.position.copy(controls.target).addScaledVector(sunDir, 1200);
    if (rain.visible) {
      rain.position.set(controls.target.x, controls.target.y, controls.target.z);
      const pos = rain.geometry.attributes.position as THREE.BufferAttribute;
      for (let i = 0; i < pos.count; i++) {
        let y = pos.getY(i) - 90 * dt;
        if (y < 0) y += 200;
        pos.setY(i, y);
      }
      pos.needsUpdate = true;
    }
  }
}
