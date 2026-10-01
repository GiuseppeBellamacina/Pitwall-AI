import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Driver, Insight, Loc } from "./live";

const S = 0.1;        // unità OpenF1 (decimetri) -> metri
const ELEV = 3;       // esagerazione dei dislivelli, altrimenti invisibili
const CAR_SCALE = 3;  // auto ingrandite per vederle anche con il circuito intero inquadrato
const TRACK_W = 16;

type Props = {
  track: number[][]; locations: Record<number, Loc>; drivers: Record<number, Driver>;
  insights: Record<number, Insight>; selected: number | null; follow: boolean;
};
type Car = { obj: THREE.Group; target: THREE.Vector3; heading: number; last?: Loc };

/** Vista 3D: pista come nastro estruso dai punti x/y/z di OpenF1, auto interpolate tra un campione e l'altro. */
export default function Track3D(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const data = useRef(props);
  data.current = props;
  const world = useRef<{ scene: THREE.Scene; camera: THREE.PerspectiveCamera; controls: OrbitControls; trackObj?: THREE.Object3D; z0: number; built: number }>(undefined);

  // scena, camera, loop di animazione: creati una volta sola
  useEffect(() => {
    const el = box.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#0b0d10");
    scene.fog = new THREE.Fog("#0b0d10", 1500, 4500);
    const camera = new THREE.PerspectiveCamera(50, 1, 1, 20000);
    camera.position.set(0, 1500, 1500);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI * 0.48;
    scene.add(new THREE.HemisphereLight("#cfd8e3", "#202428", 1.6));
    const sun = new THREE.DirectionalLight("#ffffff", 1.4);
    sun.position.set(500, 1000, 300);
    scene.add(sun);
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(40000, 40000), new THREE.MeshStandardMaterial({ color: "#0f1215" }));
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -2;
    scene.add(ground);
    world.current = { scene, camera, controls, z0: 0, built: 0 };

    const cars = new Map<number, Car>();
    let prev = performance.now();
    const behind = new THREE.Vector3();
    let raf = 0;

    const loop = () => {
      raf = requestAnimationFrame(loop);
      const now = performance.now();
      const dt = Math.min((now - prev) / 1000, 0.1);
      prev = now;
      const { locations, drivers, insights, selected, follow } = data.current;
      const z0 = world.current!.z0;
      for (const l of Object.values(locations)) {
        let car = cars.get(l.driver_number);
        if (!car) {
          car = { obj: makeCar(drivers[l.driver_number]), target: new THREE.Vector3(), heading: 0 };
          cars.set(l.driver_number, car);
          scene.add(car.obj);
          car.obj.position.copy(to3(l, z0));
        }
        if (car.last !== l) { // nuovo campione: aggiorna obiettivo e direzione di marcia
          const t = to3(l, z0);
          const d = t.clone().sub(car.target);
          if (d.lengthSq() > 1) car.heading = Math.atan2(d.x, d.z);
          car.target.copy(t);
          car.last = l;
        }
        const a = 1 - Math.exp(-dt * 6);
        car.obj.position.lerp(car.target, a);
        car.obj.rotation.y += angleDiff(car.heading, car.obj.rotation.y) * a;
        car.obj.scale.setScalar(l.driver_number === selected ? 1.6 : 1);
      }
      const leader = Object.values(insights).find((i) => i.pos === 1)?.driver_number;
      const focus = cars.get(selected ?? leader ?? -1);
      controls.enabled = !(follow && focus);
      if (follow && focus) { // camera "chase": dietro e sopra l'auto
        const h = focus.obj.rotation.y;
        behind.set(-Math.sin(h) * 70, 30, -Math.cos(h) * 70).add(focus.obj.position);
        camera.position.lerp(behind, 1 - Math.exp(-dt * 3));
        controls.target.lerp(focus.obj.position, 1 - Math.exp(-dt * 6));
        camera.lookAt(controls.target);
      } else controls.update();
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

  // pista: ricostruita quando la traccia cresce (il gateway la accumula fino a 1500 punti)
  useEffect(() => {
    const w = world.current!;
    const pts = props.track;
    const grown = pts.length - w.built >= 200 || (pts.length >= 1500 && w.built < pts.length);
    if (pts.length < 50 || (w.built && !grown)) return;
    const first = !w.built;
    w.built = pts.length;
    w.z0 = Math.min(...pts.map((p) => p[2] ?? 0));
    if (w.trackObj) w.scene.remove(w.trackObj);
    w.trackObj = makeTrack(pts.map((p) => to3({ x: p[0], y: p[1], z: p[2] }, w.z0)));
    w.scene.add(w.trackObj);
    if (first) { // inquadra il circuito intero
      const b = new THREE.Box3().setFromObject(w.trackObj);
      const c = b.getCenter(new THREE.Vector3()), r = b.getSize(new THREE.Vector3()).length() / 2;
      w.controls.target.copy(c);
      w.camera.position.set(c.x, c.y + r * 0.9, c.z + r * 0.9);
    }
  }, [props.track.length]);

  return <div ref={box} className="map three" />;
}

function to3(l: { x: number; y: number; z?: number }, z0: number) {
  return new THREE.Vector3(l.x * S, ((l.z ?? z0) - z0) * S * ELEV, -l.y * S);
}

function angleDiff(a: number, b: number) {
  return Math.atan2(Math.sin(a - b), Math.cos(a - b));
}

/** Nastro d'asfalto: per ogni punto due vertici sfalsati sul piano orizzontale, perpendicolari alla direzione. */
function makeTrack(raw: THREE.Vector3[]) {
  const pts = raw.filter((p, i) => i === 0 || p.distanceTo(raw[i - 1]) > 3);
  const pos: number[] = [], idx: number[] = [], edgeL: THREE.Vector3[] = [], edgeR: THREE.Vector3[] = [];
  const up = new THREE.Vector3(0, 1, 0);
  pts.forEach((p, i) => {
    const t = pts[Math.min(i + 1, pts.length - 1)].clone().sub(pts[Math.max(i - 1, 0)]).normalize();
    const side = t.cross(up).normalize().multiplyScalar(TRACK_W / 2);
    const l = p.clone().add(side), r = p.clone().sub(side);
    pos.push(l.x, l.y, l.z, r.x, r.y, r.z);
    edgeL.push(l.setY(l.y + 0.3));
    edgeR.push(r.setY(r.y + 0.3));
    if (i) idx.push(2 * i - 2, 2 * i - 1, 2 * i, 2 * i - 1, 2 * i + 1, 2 * i);
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.setIndex(idx);
  geo.computeVertexNormals();
  const g = new THREE.Group();
  g.add(new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: "#2a2f37", roughness: 0.9, side: THREE.DoubleSide })));
  const edge = new THREE.LineBasicMaterial({ color: "#e10600" });
  g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeL), edge));
  g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(edgeR), new THREE.LineBasicMaterial({ color: "#d8dde3" })));
  return g;
}

function makeCar(d?: Driver) {
  const color = new THREE.Color(`#${d?.team_colour ?? "888888"}`);
  const mat = new THREE.MeshStandardMaterial({ color, metalness: 0.3, roughness: 0.4 });
  const dark = new THREE.MeshStandardMaterial({ color: "#111" });
  const car = new THREE.Group();
  const part = (w: number, h: number, l: number, x: number, y: number, z: number, m = mat) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), m);
    mesh.position.set(x, y, z);
    car.add(mesh);
  };
  part(0.9, 0.6, 5, 0, 0.5, 0);        // scocca
  part(1.9, 0.15, 0.6, 0, 0.35, 2.6);  // ala anteriore
  part(1.2, 0.5, 0.25, 0, 1.1, -2.4);  // ala posteriore
  for (const [x, z] of [[-0.85, 1.7], [0.85, 1.7], [-0.85, -1.7], [0.85, -1.7]]) part(0.5, 0.7, 0.7, x, 0.35, z, dark);
  car.scale.setScalar(CAR_SCALE);

  const c = document.createElement("canvas");
  c.width = 128; c.height = 48;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = "#000a"; ctx.fillRect(0, 0, 128, 48);
  ctx.fillStyle = `#${d?.team_colour ?? "888888"}`; ctx.fillRect(0, 0, 8, 48);
  ctx.fillStyle = "#fff"; ctx.font = "bold 30px monospace"; ctx.fillText(d?.name_acronym ?? "?", 18, 35);
  const label = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false }));
  label.scale.set(8, 3, 1);
  label.position.y = 4;
  car.add(label);
  const wrapper = new THREE.Group(); // la scala "selezionato" agisce sul wrapper, senza toccare CAR_SCALE
  wrapper.add(car);
  return wrapper;
}
