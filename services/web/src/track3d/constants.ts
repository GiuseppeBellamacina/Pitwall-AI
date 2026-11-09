import * as THREE from "three";
import type { Shot } from "./types";

// Shots cycled by the camera director in "auto" mode.
export const SEQUENCE: Shot[] = ["chase", "trackside", "onboard", "heli", "trackside", "side"];

export const SHOT_LABEL: Record<Shot, string> = {
  chase: "Inseguimento",
  trackside: "Camera a bordo pista",
  onboard: "Onboard",
  heli: "Elicottero",
  side: "Carrellata laterale",
};

export const CAR_LIFT = 0.4; // m; the asphalt ribbon sits 0.3 m above the ground

// Sky colors by sun elevation.
export const NIGHT = new THREE.Color("#0b1020");
export const DUSK = new THREE.Color("#d79a6a");
export const DAY = new THREE.Color("#9cc3e4");
