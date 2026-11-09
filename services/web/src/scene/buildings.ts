// OSM buildings, prebuilt by `geo` as one GLB.

import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

/** OSM buildings, prebuilt by `geo` as one GLB in world coordinates; flat shading because the file has no normals. */
export function loadBuildings(url: string) {
  const grp = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: "#d6d2c8", roughness: 0.85, flatShading: true });
  new GLTFLoader().load(url, (gltf) => {
    gltf.scene.traverse((o) => {
      if (o instanceof THREE.Mesh) {
        o.material = mat;
        o.castShadow = o.receiveShadow = true;
      }
    });
    grp.add(gltf.scene);
  });
  return grp;
}
