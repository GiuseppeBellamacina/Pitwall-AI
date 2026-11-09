import * as THREE from "three";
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
      const d = p.drivers[l.driver_number],
        sig = `${d?.team_colour}|${d?.name_acronym}`;
      if (car && car.sig !== sig) {
        scene.remove(car.obj);
        cars.delete(l.driver_number);
        car = undefined;
      } // driver data arrived late or changed: rebuild
      if (!car) {
        car = { sig, obj: makeCar(d), target: new THREE.Vector3(), heading: 0 };
        car.obj.userData.driver = l.driver_number;
        cars.set(l.driver_number, car);
        scene.add(car.obj);
        car.obj.position.copy(onGround(g, l.x, l.y, CAR_LIFT));
      }
      if (car.last !== l) {
        // new sample: update target and heading
        const t = onGround(g, l.x, l.y, CAR_LIFT);
        const d = t.clone().sub(car.target);
        if (d.lengthSq() > 1) car.heading = Math.atan2(d.x, d.z);
        car.target.copy(t);
        car.last = l;
      }
      const a = 1 - Math.exp(-dt * 6);
      car.obj.position.lerp(car.target, a);
      // the lerp between samples can dip under a rising road
      car.obj.position.y = Math.max(car.obj.position.y, g.height(car.obj.position.x / g.S, -car.obj.position.z / g.S) + CAR_LIFT);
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
      const t = onGround(g, p.ghost.x, p.ghost.y, CAR_LIFT);
      const d = t.clone().sub(this.ghost.position);
      if (d.lengthSq() > 1) this.ghost.rotation.y = Math.atan2(d.x, d.z);
      this.ghost.position.lerp(t, 1 - Math.exp(-dt * 6));
      tilt(this.ghost, g, 1 - Math.exp(-dt * 6));
    } else if (this.ghost) {
      scene.remove(this.ghost);
      this.ghost = null;
    }
  }
}
