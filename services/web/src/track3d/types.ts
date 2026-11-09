import type * as THREE from "three";
import type { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Battle } from "../lib/strategy";
import type { Ground } from "../scene/ground";
import type { Driver, Insight, Loc } from "../types/race";
import type { Scene } from "../types/scene";

/** Camera mode chosen by the user: "auto" runs the camera director. */
export type CamMode = "auto" | "chase" | "onboard" | "heli";

/** "low": no shadows, 1x pixel ratio, 2048 px satellite, fewer trees. */
export type Quality = "high" | "low";

/** A single shot of the camera director. */
export type Shot = "chase" | "trackside" | "onboard" | "heli" | "side";

export type Props = {
  scene: Scene | null;
  track: number[][];
  locations: Record<number, Loc>;
  drivers: Record<number, Driver>;
  insights: Record<number, Insight>;
  selected: number | null;
  follow: boolean;
  onPick?: (n: number) => void;
  weather: { date?: string; rainfall: number } | null;
  battles: Battle[];
  ghost?: { x: number; y: number } | null;
  camMode: CamMode;
  onShot?: (label: string) => void;
  quality: Quality;
  session: number | null; // a new race: cars of the previous one must go
};

/** One car on the track: its mesh, where it is heading, and what it was last built from. */
export type Car = { sig: string; obj: THREE.Group; target: THREE.Vector3; heading: number; last?: Loc; compound?: string };

/** What the effects share: the three.js scene, the camera, the environment that was built and its ground. */
export type World = {
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  env?: THREE.Group;
  g: Ground;
  built: string;
  lamp?: THREE.MeshStandardMaterial;
};
