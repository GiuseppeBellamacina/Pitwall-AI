import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { audioScene } from "../audio/scene";
import { ghostMotion, motion } from "../lib/motion";
import { ground } from "../scene/ground";
import { CameraDirector } from "./director";
import { rebuildEnvironment } from "./environment";
import { Fleet, leaderOf } from "./fleet";
import { enablePicking } from "./picking";
import { Sky } from "./sky";
import type { Props, World } from "./types";

export type { CamMode, Quality } from "./types";

/** Tells the sound engine where the camera and the cars are, and which car is followed. */
function publishToAudio(p: Props, fleet: Fleet, camera: THREE.PerspectiveCamera, now: number) {
  const fwd = camera.getWorldDirection(new THREE.Vector3());
  const len = Math.hypot(fwd.x, fwd.z) || 1;
  audioScene.at = now;
  audioScene.listener = { x: camera.position.x, z: camera.position.z, rx: -fwd.z / len, rz: fwd.x / len };
  audioScene.cars = fleet.positions();
  audioScene.focus = p.follow ? (p.selected ?? leaderOf(p.insights) ?? null) : null;
}

// The renderer is created once and reads props through a ref each frame; the environment is rebuilt only when `key` changes.
export default function Track3D(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const data = useRef(props);
  data.current = props;
  const world = useRef<World>(undefined);

  useEffect(() => {
    const el = box.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    const high = props.quality === "high"; // read once: changing quality remounts the component
    renderer.setPixelRatio(high ? Math.min(devicePixelRatio, 2) : 1);
    renderer.shadowMap.enabled = high;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, 1, 1, 30000);
    camera.position.set(0, 1500, 1500);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI * 0.47;
    const sky = new Sky(scene);
    const fleet = new Fleet(scene, data.current.session);
    const director = new CameraDirector();
    world.current = { scene, camera, controls, g: ground(null), built: "" };
    enablePicking(
      renderer.domElement,
      camera,
      () => fleet.objects(),
      (n) => data.current.onPick?.(n),
    );

    let prev = performance.now(),
      raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const now = performance.now();
      const dt = Math.min((now - prev) / 1000, 0.1);
      prev = now;
      const p = data.current,
        w = world.current!;
      motion.advance(now);
      ghostMotion.advance(now);
      fleet.update(p, w.g, dt, director.shot === "onboard");
      director.update(p, fleet.focus(p), now, dt, camera, controls, w.g);
      sky.update(p, now, dt, controls, w.lamp);
      publishToAudio(p, fleet, camera, now);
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
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, []);

  const fallbackReady = props.track.length >= 1500 ? 1500 : props.track.length >= 300 ? 300 : 0;
  const key = props.scene ? `scene-${props.scene.circuit.key}` : `track-${fallbackReady}`;
  useEffect(() => {
    const w = world.current!;
    if (w.built === key || (!props.scene && !fallbackReady)) return;
    w.built = key;
    rebuildEnvironment(w, props);
  }, [key]);

  return <div ref={box} className="map three" />;
}
