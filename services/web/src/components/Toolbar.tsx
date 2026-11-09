import type { CamMode, Quality } from "../track3d/types";
import GhostToggle from "./GhostToggle";
import SoundToggle from "./SoundToggle";

const CAMS: [CamMode, string][] = [
  ["auto", "Regia"],
  ["chase", "Inseguimento"],
  ["onboard", "Onboard"],
  ["heli", "Elicottero"],
];

type Props = {
  view: string;
  onView: (v: string) => void;
  webgl: boolean;
  quality: Quality;
  onQuality: (q: Quality) => void;
  follow: boolean;
  onFollow: (follow: boolean) => void;
  followName: string; // acronym of the driver the camera follows
  cam: CamMode;
  onCam: (c: CamMode) => void;
  ghost: boolean;
  onGhost: (on: boolean) => void;
  sound: boolean;
  onSound: () => void;
};

/** Map controls: 2D/3D, graphics preset, free/follow camera and the shot choice. */
export default function Toolbar({
  view,
  onView,
  webgl,
  quality,
  onQuality,
  follow,
  onFollow,
  followName,
  cam,
  onCam,
  ghost,
  onGhost,
  sound,
  onSound,
}: Props) {
  return (
    <div className="toolbar">
      <div className="seg" role="group" aria-label="Vista mappa">
        <button
          type="button"
          aria-pressed={view === "3d"}
          onClick={() => onView("3d")}
          disabled={!webgl}
          title={webgl ? undefined : "Il browser non supporta WebGL"}
        >
          3D
        </button>
        <button type="button" aria-pressed={view === "2d"} onClick={() => onView("2d")}>
          2D
        </button>
      </div>
      {view === "3d" && (
        <div className="seg" role="group" aria-label="Qualità grafica">
          <button
            type="button"
            aria-pressed={quality === "high"}
            onClick={() => onQuality("high")}
            title="Ombre, satellite in alta risoluzione"
          >
            Alta
          </button>
          <button
            type="button"
            aria-pressed={quality === "low"}
            onClick={() => onQuality("low")}
            title="Per PC poco potenti: niente ombre, meno alberi"
          >
            Leggera
          </button>
        </div>
      )}
      {view === "3d" && (
        <button type="button" className="cam" aria-pressed={follow} onClick={() => onFollow(!follow)}>
          {follow ? `Segui ${followName}` : "Camera libera"}
        </button>
      )}
      {view === "3d" && <GhostToggle on={ghost} onToggle={() => onGhost(!ghost)} />}
      {view === "3d" && <SoundToggle on={sound} onToggle={onSound} />}
      {view === "3d" && follow && (
        <div className="seg" role="group" aria-label="Inquadratura">
          {CAMS.map(([k, label]) => (
            <button type="button" key={k} aria-pressed={cam === k} onClick={() => onCam(k)}>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
