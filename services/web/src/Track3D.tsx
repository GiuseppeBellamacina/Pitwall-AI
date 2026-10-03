import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Driver, Insight, Loc, Scene } from "./live";
import { at, tilt, CAR_SCALE, ground, nearestIndex, TYRE_COLOR, loadBuildings, makeBarriers, makeBoards, makeCar, makeLamps, makeGantry, makeKerbs, makeRain, makeStands, makeTerrain, makeTrack, makeTrees, makeWater, type Ground } from "./scene3d";
import type { Battle } from "./strategy";
import { sunPosition } from "./sun";

type Props = {
  scene: Scene | null; track: number[][]; locations: Record<number, Loc>; drivers: Record<number, Driver>;
  insights: Record<number, Insight>; selected: number | null; follow: boolean; onPick?: (n: number) => void;
  weather: { date?: string; rainfall: number } | null; battles: Battle[]; ghost?: { x: number; y: number } | null;
  camMode: CamMode; onShot?: (label: string) => void;
  quality: Quality; session: number | null; // a new race: cars of the previous one must go
};
/** Camera mode chosen by the user: "auto" runs the camera director. */
export type CamMode = "auto" | "chase" | "onboard" | "heli";
type Shot = "chase" | "trackside" | "onboard" | "heli" | "side";
// Camera director: shots cycled in this order when camMode is "auto".
const SEQUENCE: Shot[] = ["chase", "trackside", "onboard", "heli", "trackside", "side"];
const SHOT_LABEL: Record<Shot, string> = { chase: "Inseguimento", trackside: "Camera a bordo pista", onboard: "Onboard", heli: "Elicottero", side: "Carrellata laterale" };
const CAR_LIFT = 0.4; // m above the ground height: the asphalt ribbon sits 0.3 m above it, so cars rest on top of the track
type Car = { sig: string; obj: THREE.Group; target: THREE.Vector3; heading: number; last?: Loc; compound?: string };

const NIGHT = new THREE.Color("#0b1020"), DUSK = new THREE.Color("#d79a6a"), DAY = new THREE.Color("#9cc3e4");

/**
 * 3D race view: real-world environment from the `geo` service (satellite, terrain, buildings, woods),
 * generated trackside elements, live cars, ghost car, DRS battle lines, real sun position and rain.
 *
 * The renderer is created once; props are read each frame through a ref. The environment is rebuilt
 * when the scene arrives (or, without a scene, when the live track trace is long enough).
 * @param props.scene circuit scene from `geo`, or null (fallback built from `track`)
 * @param props.selected selected driver; `follow` makes the camera track it (or the leader)
 * @param props.camMode fixed shot or "auto" director; `onShot` receives the current shot label
 * @param props.ghost best-lap ghost of the selected driver, if any
 * @param props.onPick called with the driver number when a car is clicked
 */
/** Graphics preset: "low" turns off shadows, renders at 1x and uses the 2048 px satellite and fewer trees. */
export type Quality = "high" | "low";

export default function Track3D(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const data = useRef(props);
  data.current = props;
  const world = useRef<{ scene: THREE.Scene; camera: THREE.PerspectiveCamera; controls: OrbitControls; env?: THREE.Group; g: Ground; built: string; lamp?: THREE.MeshStandardMaterial }>(undefined);

  useEffect(() => {
    const el = box.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    const high = props.quality === "high"; // read once: changing quality remounts the component
    renderer.setPixelRatio(high ? Math.min(devicePixelRatio, 2) : 1);
    renderer.shadowMap.enabled = high;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = DAY.clone();
    scene.fog = new THREE.Fog(DAY.clone(), 2500, 9000);
    const camera = new THREE.PerspectiveCamera(50, 1, 1, 30000);
    camera.position.set(0, 1500, 1500);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI * 0.47;
    const hemi = new THREE.HemisphereLight("#dfe8f2", "#4a5a3a", 1.2);
    const sun = new THREE.DirectionalLight("#fff4e0", 2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -350, right: 350, top: 350, bottom: -350, near: 1, far: 3000 });
    scene.add(hemi, sun, sun.target);
    const rain = makeRain();
    scene.add(rain);
    // one preallocated LineSegments for all DRS battles (up to 19 pairs): updated in place, no per-frame allocation
    const battlePos = new Float32Array(19 * 2 * 3);
    const battleGeo = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(battlePos, 3));
    const battleLines = new THREE.LineSegments(battleGeo, new THREE.LineBasicMaterial({ color: "#ffd400" }));
    battleLines.frustumCulled = false;
    scene.add(battleLines);
    let ghostCar: THREE.Group | null = null;
    let raceSeen: number | null = data.current.session;
    world.current = { scene, camera, controls, g: ground(null), built: "" };

    const cars = new Map<number, Car>();
    const ray = new THREE.Raycaster();
    let down = { x: 0, y: 0 };
    const onDown = (e: PointerEvent) => { down = { x: e.clientX, y: e.clientY }; };
    const onUp = (e: PointerEvent) => { // a click (not a drag) on a car selects it
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
      const r = renderer.domElement.getBoundingClientRect();
      ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
      let o: THREE.Object3D | null = ray.intersectObjects([...cars.values()].map((c) => c.obj), true)[0]?.object ?? null;
      while (o && o.userData.driver == null) o = o.parent;
      if (o) data.current.onPick?.(o.userData.driver);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    const sunDir = new THREE.Vector3(), camPos = new THREE.Vector3(), look = new THREE.Vector3(), lookNow = new THREE.Vector3();
    const fwd = new THREE.Vector3(), side = new THREE.Vector3(), fixed = new THREE.Vector3();
    // Director state: current shot, its end time, sequence step, whether the next frame is a hard cut.
    let shot: Shot = "chase", shotUntil = 0, step = 0, cut = true, told = "";

    /**
     * Fixed trackside camera position at the next corner ahead of the car.
     * @returns world position, or null without a scene or corners
     */
    const tracksideFor = (car: THREE.Vector3) => {
      const sc = data.current.scene, g = world.current!.g;
      if (!sc) return null;
      const o = sc.circuit.outline, n = o.length;
      const here = nearestIndex(o, car.x / g.S, -car.z / g.S);
      let best: { k: number; ahead: number } | null = null;
      for (const c of sc.circuit.corners) {
        const k = nearestIndex(o, c.x, c.y), ahead = (k - here + n) % n;
        if (ahead > 15 && (!best || ahead < best.ahead)) best = { k, ahead };
      }
      if (!best) return null;
      const a = o[best.k], b = o[(best.k + 3) % n];
      const p = at(g, a[0], a[1]), dir = at(g, b[0], b[1]).sub(p).setY(0).normalize();
      return p.add(dir.cross(new THREE.Vector3(0, 1, 0)).multiplyScalar(48)).setY(p.y + 11);
    };
    let prev = performance.now(), raf = 0, sunAt = 0;

    const loop = () => {
      raf = requestAnimationFrame(loop);
      const now = performance.now();
      const dt = Math.min((now - prev) / 1000, 0.1);
      prev = now;
      const p = data.current, g = world.current!.g;

      if (p.session !== raceSeen) { // new race: drop every car (other drivers, teams, liveries) and the ghost of the old one
        raceSeen = p.session;
        for (const c of cars.values()) scene.remove(c.obj);
        cars.clear();
        if (ghostCar) { scene.remove(ghostCar); ghostCar = null; }
      }
      const leaderNow = Object.values(p.insights).find((i) => i.pos === 1)?.driver_number;
      for (const l of Object.values(p.locations)) {
        let car = cars.get(l.driver_number);
        const d = p.drivers[l.driver_number], sig = `${d?.team_colour}|${d?.name_acronym}`;
        if (car && car.sig !== sig) { scene.remove(car.obj); cars.delete(l.driver_number); car = undefined; } // driver data arrived late or changed: rebuild
        if (!car) {
          car = { sig, obj: makeCar(d), target: new THREE.Vector3(), heading: 0 };
          car.obj.userData.driver = l.driver_number;
          cars.set(l.driver_number, car);
          scene.add(car.obj);
          car.obj.position.copy(at(g, l.x, l.y, CAR_LIFT));
        }
        if (car.last !== l) { // new sample: update target and heading
          const t = at(g, l.x, l.y, CAR_LIFT);
          const d = t.clone().sub(car.target);
          if (d.lengthSq() > 1) car.heading = Math.atan2(d.x, d.z);
          car.target.copy(t);
          car.last = l;
        }
        const a = 1 - Math.exp(-dt * 6);
        car.obj.position.lerp(car.target, a);
        // never below the asphalt: the lerp between two samples can dip under a rising road (ribbon is 0.3 m above the ground)
        car.obj.position.y = Math.max(car.obj.position.y, g.height(car.obj.position.x / g.S, -car.obj.position.z / g.S) + CAR_LIFT);
        car.obj.rotation.y += Math.atan2(Math.sin(car.heading - car.obj.rotation.y), Math.cos(car.heading - car.obj.rotation.y)) * a;
        tilt(car.obj, g, a); // follow uphill / downhill (pitch) and cross slope (roll), not just the heading
        const tcam = p.follow && shot === "onboard" && l.driver_number === (p.selected ?? leaderNow); // T-cam above the airbox: hide label, no scaling
        car.obj.scale.setScalar(tcam ? 1 : l.driver_number === p.selected ? 1.5 : 1);
        if (car.obj.userData.label) car.obj.userData.label.visible = !tcam;
        const comp = p.insights[l.driver_number]?.compound; // tyre sidewall shows the current compound
        if (comp && comp !== car.compound) { car.obj.userData.tyreMat.color.set(TYRE_COLOR[comp] ?? "#888"); car.compound = comp; }
      }

      // best-lap ghost of the selected driver
      if (p.ghost && p.selected != null) {
        if (!ghostCar || ghostCar.userData.driver !== p.selected) {
          if (ghostCar) scene.remove(ghostCar);
          ghostCar = makeCar(p.drivers[p.selected], true);
          ghostCar.userData.driver = p.selected;
          scene.add(ghostCar);
        }
        const t = at(g, p.ghost.x, p.ghost.y, CAR_LIFT);
        const d = t.clone().sub(ghostCar.position);
        if (d.lengthSq() > 1) ghostCar.rotation.y = Math.atan2(d.x, d.z);
        ghostCar.position.lerp(t, 1 - Math.exp(-dt * 6));
        tilt(ghostCar, g, 1 - Math.exp(-dt * 6));
      } else if (ghostCar) { scene.remove(ghostCar); ghostCar = null; }

      // lines between cars in DRS battles
      let segs = 0;
      for (const b of p.battles.slice(0, 19)) {
        const A = cars.get(b.attacker)?.obj.position, B = cars.get(b.defender)?.obj.position;
        if (!A || !B) continue;
        battlePos.set([A.x, A.y + 3, A.z, B.x, B.y + 3, B.z], segs * 6);
        segs++;
      }
      battleGeo.setDrawRange(0, segs * 2);
      battleGeo.attributes.position.needsUpdate = true;

      const leader = Object.values(p.insights).find((i) => i.pos === 1)?.driver_number;
      const focus = cars.get(p.selected ?? leader ?? -1);
      controls.enabled = !(p.follow && focus);
      if (!(p.follow && focus) && told) { told = ""; cut = true; shotUntil = 0; p.onShot?.(""); }
      if (p.follow && focus) {
        const car = focus.obj.position, h = focus.obj.rotation.y;
        fwd.set(Math.sin(h), 0, Math.cos(h));
        side.set(Math.cos(h), 0, -Math.sin(h));
        // fixed shot if the user picked one, otherwise the director rotates through SEQUENCE
        if (p.camMode !== "auto") { if (shot !== p.camMode) { shot = p.camMode; cut = true; } }
        else if (now > shotUntil || (shot === "trackside" && fixed.distanceTo(car) > 280)) {
          shot = SEQUENCE[step++ % SEQUENCE.length];
          const spot = shot === "trackside" ? tracksideFor(car) : null;
          if (shot === "trackside") { if (spot) fixed.copy(spot); else shot = "heli"; }
          shotUntil = now + (shot === "trackside" ? 15000 : shot === "onboard" ? 7000 : 9000);
          cut = true;
        }
        if (told !== shot) { told = shot; p.onShot?.(SHOT_LABEL[shot]); }
        const C = CAR_SCALE;
        switch (shot) {
          case "chase": camPos.copy(car).addScaledVector(fwd, -32 * C).setY(car.y + 12 * C); look.copy(car).addScaledVector(fwd, 12 * C); break;
          case "onboard": camPos.copy(car).addScaledVector(fwd, 0.15 * C).setY(car.y + 1.45 * C); look.copy(car).addScaledVector(fwd, 30 * C).setY(car.y - 0.2 * C + Math.tan(focus.obj.userData.tilt?.p ?? 0) * 30 * C); break; // the view follows the slope
          case "trackside": camPos.copy(fixed); look.copy(car); break;
          case "heli": { const a = now * 0.00012; camPos.set(car.x + Math.cos(a) * 150, car.y + 120, car.z + Math.sin(a) * 150); look.copy(car); break; }
          case "side": camPos.copy(car).addScaledVector(side, 20 * C).addScaledVector(fwd, -4 * C).setY(car.y + 8 * C); look.copy(car).addScaledVector(fwd, 6 * C); break;
        }
        const clear = shot === "onboard" ? 0.5 : 5; // never below the terrain
        camPos.y = Math.max(camPos.y, g.height(camPos.x / g.S, -camPos.z / g.S) + clear);
        const rate = shot === "onboard" ? 25 : shot === "trackside" ? 50 : 3.5;
        // onboard is rigidly attached to the car: smoothing would leave it metres behind at scaled size
        if (cut || shot === "onboard") { camera.position.copy(camPos); lookNow.copy(look); cut = false; }
        else { camera.position.lerp(camPos, 1 - Math.exp(-dt * rate)); lookNow.lerp(look, 1 - Math.exp(-dt * 8)); }
        camera.lookAt(lookNow);
        controls.target.copy(lookNow);
      } else controls.update();

      // real sun (event time + location) and rain, updated once per second
      if (now - sunAt > 1000) {
        sunAt = now;
        const geo = p.scene?.geo;
        let el = 0.8, az = 3.6;
        if (geo && p.weather?.date) ({ elevation: el, azimuth: az } = sunPosition(new Date(p.weather.date), geo.lat, geo.lon));
        const e = geo?.east ?? [1, 0], n = geo?.north ?? [0, 1];
        const dx = Math.sin(az) * e[0] + Math.cos(az) * n[0], dy = Math.sin(az) * e[1] + Math.cos(az) * n[1];
        sunDir.set(Math.cos(el) * dx, Math.sin(el), -Math.cos(el) * dy).normalize();
        const day = THREE.MathUtils.clamp(el / 0.35, 0, 1);
        const sky = (scene.background as THREE.Color).copy(NIGHT).lerp(DUSK, THREE.MathUtils.clamp(el / 0.1 + 1, 0, 1)).lerp(DAY, day);
        if (p.weather?.rainfall) sky.lerp(new THREE.Color("#6b7480"), 0.6);
        (scene.fog as THREE.Fog).color.copy(sky);
        sun.intensity = el > 0 ? 0.6 + 1.8 * day * (p.weather?.rainfall ? 0.4 : 1) : 0;
        hemi.intensity = 0.25 + 0.95 * day;
        rain.visible = !!p.weather?.rainfall;
        if (world.current!.lamp) world.current!.lamp.emissiveIntensity = 2.5 * (1 - day); // lamps come on at dusk
      }
      sun.target.position.copy(controls.target);
      sun.position.copy(controls.target).addScaledVector(sunDir, 1200);
      if (rain.visible) {
        rain.position.set(controls.target.x, controls.target.y, controls.target.z);
        const pos = rain.geometry.attributes.position as THREE.BufferAttribute;
        for (let i = 0; i < pos.count; i++) { let y = pos.getY(i) - 90 * dt; if (y < 0) y += 200; pos.setY(i, y); }
        pos.needsUpdate = true;
      }
      renderer.render(scene, camera);
    };
    loop();

    const ro = new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = el;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    });
    ro.observe(el);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); controls.dispose(); renderer.dispose(); el.removeChild(renderer.domElement); };
  }, []);

  const fallbackReady = props.track.length >= 1500 ? 1500 : props.track.length >= 300 ? 300 : 0;
  const key = props.scene ? `scene-${props.scene.circuit.key}` : `track-${fallbackReady}`;
  useEffect(() => {
    const w = world.current!;
    if (w.built === key || (!props.scene && !fallbackReady)) return;
    w.built = key;
    if (w.env) w.scene.remove(w.env);
    const sc = props.scene;
    const g = (w.g = ground(sc));
    const env = new THREE.Group();
    let outline: number[][];
    if (sc) {
      outline = sc.circuit.outline;
      if (sc.geo) {
        const low = props.quality === "low";
        env.add(makeTerrain(sc, g, low ? sc.geo.satelliteLow : sc.geo.satellite, low ? 192 : 384), loadBuildings(sc.geo.buildingsUrl),
          makeTrees(sc, g, low ? 2500 : Infinity, !low), makeWater(sc, g));
      }
      env.add(makeTrack(outline, g, props.quality === "high"), makeKerbs(sc, g), makeGantry(sc, g), makeStands(sc, g), makeBoards(sc, g));
      w.lamp = undefined;
      if (props.quality === "high") { // detail that only pays off with a real GPU: guard rails and night-glowing light poles
        const lamps = makeLamps(outline, g);
        w.lamp = lamps.userData.lamp;
        env.add(makeBarriers(outline, g), lamps);
      }
    } else {
      outline = props.track.filter((_, i) => i % 3 === 0);
      env.add(makeTrack(outline, g, props.quality === "high"));
    }
    if (!sc?.geo) { // no satellite data: plain lawn under the track
      const lawn = new THREE.Mesh(new THREE.PlaneGeometry(40000, 40000), new THREE.MeshStandardMaterial({ color: "#3d4a36" }));
      lawn.rotation.x = -Math.PI / 2;
      lawn.position.y = -0.5;
      lawn.receiveShadow = true;
      env.add(lawn);
    }
    w.env = env;
    w.scene.add(env);
    // frame the whole circuit
    const pts = outline.map(([x, y]) => at(g, x, y));
    const b = new THREE.Box3().setFromPoints(pts);
    const c = b.getCenter(new THREE.Vector3()), r = b.getSize(new THREE.Vector3()).length() / 2;
    w.controls.target.copy(c);
    w.camera.position.set(c.x - r * 0.15, c.y + r * 0.75, c.z + r * 0.95);
  }, [key]);

  return <div ref={box} className="map three" />;
}
