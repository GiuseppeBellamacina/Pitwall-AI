import * as THREE from "three";
import { ghostMotion, motion, retired } from "../lib/motion";
import { makeCar, TYRE_COLOR } from "../scene/car";
import type { Ground } from "../scene/ground";
import { onGround, tilt } from "../scene/ground";
import type { Insight } from "../types/race";
import { CAR_LIFT } from "./constants";
import type { Car, Props } from "./types";

/** Driver number of the race leader, if the standings are known. */
export const leaderOf = (insights: Record<number, Insight>) => Object.values(insights).find((i) => i.pos === 1)?.driver_number;

/** The cars on the track (one mesh per driver), the best-lap ghost and the DRS battle lines, kept in sync with the live data. */
export class Fleet {
  private cars = new Map<number, Car>();
  private ghost: THREE.Group | null = null;
  private raceSeen: number | null;
  // one preallocated LineSegments for up to 19 DRS battles, updated in place
  private battlePos = new Float32Array(19 * 2 * 3);
  private battleGeo = new THREE.BufferGeometry();

  constructor(
    private scene: THREE.Scene,
    session: number | null,
  ) {
    this.raceSeen = session;
    this.battleGeo.setAttribute("position", new THREE.BufferAttribute(this.battlePos, 3));
    const lines = new THREE.LineSegments(this.battleGeo, new THREE.LineBasicMaterial({ color: "#ffd400" }));
    lines.frustumCulled = false;
    scene.add(lines);
  }

  /** The meshes of every car, for picking. */
  objects() {
    return [...this.cars.values()].map((c) => c.obj);
  }

  /** Where the cars are on the ground (world metres), for the free-camera sound; retired cars make no noise. */
  positions() {
    return [...this.cars.entries()].map(([id, c]) => ({ id, x: c.obj.position.x, z: c.obj.position.z }));
  }

  /** The car the camera should look at: the selected driver, else the leader. */
  focus(p: Props) {
    return this.cars.get(p.selected ?? leaderOf(p.insights) ?? -1);
  }

  /** Moves every car toward its latest position, handles a new race, the ghost and the battle lines. */
  update(p: Props, g: Ground, dt: number, onboardShot: boolean) {
    const { scene, cars } = this;
    if (p.session !== this.raceSeen) {
      // new race: drop every car (other drivers, teams, liveries) and the ghost of the old one
      this.raceSeen = p.session;
      for (const c of cars.values()) scene.remove(c.obj);
      cars.clear();
      if (this.ghost) {
        scene.remove(this.ghost);
        this.ghost = null;
      }
    }
    const leaderNow = leaderOf(p.insights);
    for (const l of Object.values(p.locations)) {
      let car = cars.get(l.driver_number);
      if (retired(l.driver_number)) {
        if (car) {
          scene.remove(car.obj);
          cars.delete(l.driver_number);
        }
        continue;
      }
      const d = p.drivers[l.driver_number];
      if (!d) {
        // no driver data (not announced, or not in the race): nothing to draw yet, never a nameless car left on the road
        if (car) {
          scene.remove(car.obj);
          cars.delete(l.driver_number);
        }
        continue;
      }
      const sig = `${d.team_colour}|${d.name_acronym}`;
      if (car && car.sig !== sig) {
        scene.remove(car.obj);
        cars.delete(l.driver_number);
        car = undefined;
      } // driver data arrived late or changed: rebuild
      if (!car) {
        car = { sig, obj: makeCar(d), heading: 0 };
        car.obj.userData.driver = l.driver_number;
        cars.set(l.driver_number, car);
        scene.add(car.obj);
      }
      // where the car is at the drawing time: interpolated between recorded positions (lib/motion), so it glides instead of jumping
      const pose = motion.at(l.driver_number);
      const t = onGround(g, pose?.x ?? l.x, pose?.y ?? l.y, CAR_LIFT);
      if (pose?.heading != null) car.heading = pose.heading;
      const a = 1 - Math.exp(-dt * 12);
      if (car.obj.position.lengthSq() === 0) car.obj.rotation.y = car.heading; // just built: no turning from the origin
      car.obj.position.copy(t);
      car.obj.rotation.y += Math.atan2(Math.sin(car.heading - car.obj.rotation.y), Math.cos(car.heading - car.obj.rotation.y)) * a;
      tilt(car.obj, g, a);
      const tcam = p.follow && onboardShot && l.driver_number === (p.selected ?? leaderNow); // T-cam above the airbox: hide label, no scaling
      car.obj.scale.setScalar(tcam ? 1 : l.driver_number === p.selected ? 1.5 : 1);
      if (car.obj.userData.label) car.obj.userData.label.visible = !tcam;
      const comp = p.insights[l.driver_number]?.compound; // tyre sidewall shows the current compound
      if (comp && comp !== car.compound) {
        car.obj.userData.tyreMat.color.set(TYRE_COLOR[comp] ?? "#888");
        car.compound = comp;
      }
    }

    this.updateGhost(p, g, dt);

    let segs = 0;
    for (const b of p.battles.slice(0, 19)) {
      const A = cars.get(b.attacker)?.obj.position,
        B = cars.get(b.defender)?.obj.position;
      if (!A || !B) continue;
      this.battlePos.set([A.x, A.y + 3, A.z, B.x, B.y + 3, B.z], segs * 6);
      segs++;
    }
    this.battleGeo.setDrawRange(0, segs * 2);
    this.battleGeo.attributes.position.needsUpdate = true;
  }

  /** The semi-transparent best-lap car of the selected driver. */
  private updateGhost(p: Props, g: Ground, dt: number) {
    const { scene } = this;
    if (p.ghost && p.selected != null) {
      if (!this.ghost || this.ghost.userData.driver !== p.selected) {
        if (this.ghost) scene.remove(this.ghost);
        this.ghost = makeCar(p.drivers[p.selected], true);
        this.ghost.userData.driver = p.selected;
        scene.add(this.ghost);
      }
      const pose = ghostMotion.at(p.selected);
      const t = onGround(g, pose?.x ?? p.ghost.x, pose?.y ?? p.ghost.y, CAR_LIFT);
      const a = 1 - Math.exp(-dt * 12);
      if (this.ghost.position.lengthSq() === 0) this.ghost.rotation.y = pose?.heading ?? 0; // just built: no turning from the origin
      this.ghost.position.copy(t);
      if (pose?.heading != null) {
        const h = pose.heading;
        this.ghost.rotation.y += Math.atan2(Math.sin(h - this.ghost.rotation.y), Math.cos(h - this.ghost.rotation.y)) * a;
      }
      tilt(this.ghost, g, a);
    } else if (this.ghost) {
      scene.remove(this.ghost);
      this.ghost = null;
    }
  }
}
