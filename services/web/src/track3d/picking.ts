import * as THREE from "three";

/** A click (not a drag) on a car selects it: raycast from the pointer to the car objects, up to the one tagged with a driver. */
export function enablePicking(dom: HTMLElement, camera: THREE.Camera, cars: () => THREE.Object3D[], onPick: (driver: number) => void) {
  const ray = new THREE.Raycaster();
  let down = { x: 0, y: 0 };
  dom.addEventListener("pointerdown", (e) => {
    down = { x: e.clientX, y: e.clientY };
  });
  dom.addEventListener("pointerup", (e) => {
    if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
    const r = dom.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
    let o: THREE.Object3D | null = ray.intersectObjects(cars(), true)[0]?.object ?? null;
    while (o && o.userData.driver == null) o = o.parent;
    if (o) onPick(o.userData.driver);
  });
}
