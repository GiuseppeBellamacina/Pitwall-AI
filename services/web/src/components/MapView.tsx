import { lazy, Suspense } from "react";
import type { Live } from "../hooks/useLive";
import type { Battle } from "../lib/strategy";
import type { CamMode, Quality } from "../track3d/types";
import type { Scene } from "../types/scene";
import { ErrorBoundary } from "./ErrorBoundary";
import { StartLights } from "./StartLights";
import TrackMap from "./TrackMap";

const Track3D = lazy(() => import("../track3d/Track3D")); // three.js is loaded only when the 3D view is used

type Props = {
  live: Live;
  view: string;
  onView: (v: string) => void;
  quality: Quality;
  onQuality: (q: Quality) => void;
  scene: Scene | null;
  selected: number | null;
  follow: boolean;
  onPick: (n: number | null) => void;
  battles: Battle[];
  cam: CamMode;
  ghost: boolean; // show the best-lap ghost car of the selected driver
  onShot: (label: string) => void;
};

/** The track: the 3D view (with a fallback if the GPU gives up) or the simple 2D map. */
export default function MapView({
  live: s,
  view,
  onView,
  quality,
  onQuality,
  scene,
  selected,
  follow,
  onPick,
  battles,
  cam,
  ghost,
  onShot,
}: Props) {
  if (view !== "3d") {
    return <TrackMap outline={scene?.circuit.outline} track={s.track} locations={s.locations} drivers={s.drivers} selected={selected} />;
  }
  return (
    <ErrorBoundary
      fallback={(_, reset) => (
        <div className="map empty stage-msg" role="alert">
          <p>
            <b>La vista 3D si è interrotta.</b> Può succedere con schede video o driver datati.
          </p>
          <div className="stage-msg-actions">
            <button
              type="button"
              onClick={() => {
                reset();
                onView("2d");
              }}
            >
              Passa alla 2D
            </button>
            <button
              type="button"
              className="ghost-btn"
              onClick={() => {
                onQuality("low");
                reset();
              }}
            >
              Riprova in grafica leggera
            </button>
          </div>
        </div>
      )}
    >
      <Suspense
        fallback={
          <div className="map empty stage-msg">
            <StartLights small />
            <p>Carico la vista 3D…</p>
          </div>
        }
      >
        <Track3D
          key={quality}
          quality={quality}
          session={s.lifecycle.session}
          scene={scene}
          track={s.track}
          locations={s.locations}
          drivers={s.drivers}
          insights={s.insights}
          selected={selected}
          follow={follow}
          onPick={onPick}
          weather={s.weather}
          battles={battles}
          camMode={cam}
          onShot={onShot}
          ghost={ghost && selected != null ? (s.ghosts[selected] ?? null) : null}
        />
      </Suspense>
    </ErrorBoundary>
  );
}
