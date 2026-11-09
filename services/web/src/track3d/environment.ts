import * as THREE from "three";
import { loadBuildings } from "../scene/buildings";
import { ground, onGround } from "../scene/ground";
import { makeTrees, makeWater } from "../scene/nature";
import { makePitLane } from "../scene/pitlane";
import { makeTerrain } from "../scene/terrain";
import { makeBarriers, makeKerbs, makeLamps, makeTrack } from "../scene/track";
import { makeBoards, makeGantry, makeStands } from "../scene/trackside";
import type { Props, World } from "./types";

/** Replaces the static environment (terrain, track, buildings...) with the one of the current scene, and frames the camera on it. */
export function rebuildEnvironment(w: World, props: Props) {
  if (w.env) w.scene.remove(w.env);
  const sc = props.scene;
  w.g = ground(sc);
  const g = w.g;
  const env = new THREE.Group();
  let outline: number[][];
  if (sc) {
    outline = sc.circuit.outline;
    if (sc.geo) {
      const low = props.quality === "low";
      env.add(
        makeTerrain(sc, g, low ? sc.geo.satelliteLow : sc.geo.satellite, low ? 192 : 384),
        loadBuildings(sc.geo.buildingsUrl),
        makeTrees(sc, g, low ? 2500 : Infinity, !low),
        makeWater(sc, g),
      );
    }
    env.add(
      makeTrack(outline, g, props.quality === "high"),
      makeKerbs(sc, g),
      makeGantry(sc, g),
      makeStands(sc, g),
      makePitLane(sc, g),
      makeBoards(sc, g),
    );
    w.lamp = undefined;
    if (props.quality === "high") {
      // detail that only pays off with a real GPU: guard rails and night-glowing light poles
      const lamps = makeLamps(outline, g);
      w.lamp = lamps.userData.lamp;
      env.add(makeBarriers(outline, g), lamps);
    }
  } else {
    outline = props.track.filter((_, i) => i % 3 === 0);
    env.add(makeTrack(outline, g, props.quality === "high"));
  }
  if (!sc?.geo) {
    // no satellite data: plain lawn under the track
    const lawn = new THREE.Mesh(new THREE.PlaneGeometry(40000, 40000), new THREE.MeshStandardMaterial({ color: "#3d4a36" }));
    lawn.rotation.x = -Math.PI / 2;
    lawn.position.y = -0.5;
    lawn.receiveShadow = true;
    env.add(lawn);
  }
  w.env = env;
  w.scene.add(env);
  const pts = outline.map(([x, y]) => onGround(g, x, y));
  const b = new THREE.Box3().setFromPoints(pts);
  const c = b.getCenter(new THREE.Vector3()),
    r = b.getSize(new THREE.Vector3()).length() / 2;
  w.controls.target.copy(c);
  w.camera.position.set(c.x - r * 0.15, c.y + r * 0.75, c.z + r * 0.95);
}
