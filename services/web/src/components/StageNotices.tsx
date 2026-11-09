import type { SceneStatus } from "../types/scene";
import { StartLights } from "./StartLights";

/** "Waiting for the first race" / "the cars are arriving" over the empty map. */
export function WaitingForCars({ phase }: { phase: "idle" | "racing" }) {
  return (
    <div className="stage-wait" role="status">
      <StartLights small />
      <p>
        <b>{phase === "idle" ? "In attesa della prima gara" : "Le auto stanno arrivando"}</b>
      </p>
      <small>{phase === "idle" ? "Il replay sta preparando la playlist di gare." : "Le posizioni compaiono tra pochi secondi."}</small>
    </div>
  );
}

/** Why the 3D map is simplified: geo is still building the scene, or the circuit has no geodata. */
export function SceneNote({ status }: { status: SceneStatus }) {
  if (status === "building")
    return (
      <p className="scene-note" role="status">
        Ricostruisco il circuito in 3D: la prima volta servono alcuni minuti. Intanto vedi la pista semplificata.
      </p>
    );
  if (status === "unavailable")
    return <p className="scene-note">Dati geografici non disponibili per questo circuito: mappa 3D semplificata.</p>;
  return null;
}
