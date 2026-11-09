import { memo, useMemo } from "react";
import { finishLine, pitLanePoints } from "../lib/minimap";
import { retired } from "../lib/motion";
import type { Driver, Loc } from "../types/race";
import type { Scene } from "../types/scene";

type Props = {
  scene: Scene | null;
  track: number[][]; // fallback outline built from the cars' positions
  locations: Record<number, Loc>;
  drivers: Record<number, Driver>;
  selected: number | null;
  onPick: (n: number) => void;
};

const pts = (line: number[][]) => line.map(([x, y]) => `${x},${-y}`).join(" ");

/** The part that never moves (circuit, pit lane, finish line): built once per circuit, not on every position update. */
const Backdrop = memo(function Backdrop({ outline, scene, r }: { outline: number[][]; scene: Scene | null; r: number }) {
  const pit = useMemo(() => pitLanePoints(outline, scene?.circuit.pitLane), [outline, scene]);
  const finish = useMemo(() => finishLine(outline, scene?.circuit.pitLane?.finish), [outline, scene]);
  const mid = pit[Math.floor(pit.length / 2)];
  return (
    <>
      <polyline className="mm-track" points={pts(outline)} strokeWidth={r * 1.1} />
      {pit.length > 1 && (
        <>
          <polyline className="mm-pit" points={pts(pit)} strokeWidth={r * 1.1} />
          <text className="mm-label mm-pit-label" x={mid[0]} y={-mid[1] + r * 3.6} fontSize={r * 2.6}>
            PIT
          </text>
        </>
      )}
      {finish && (
        <>
          <polyline className="mm-finish" points={pts(finish)} strokeWidth={r * 0.9} />
          <text className="mm-label" x={finish[1][0]} y={-finish[1][1] - r * 1.4} fontSize={r * 2.6}>
            S/F
          </text>
        </>
      )}
    </>
  );
});

/** Corner minimap for the 3D view: the circuit, every car, the selected driver highlighted, the pit lane and the finish line. */
export default function MiniMap({ scene, track, locations, drivers, selected, onPick }: Props) {
  const outline = scene?.circuit.outline?.length ? scene.circuit.outline : track;
  const frame = useMemo(() => {
    const xs = outline.map((p) => p[0]),
      ys = outline.map((p) => -p[1]);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const size = Math.max(x1 - x0, y1 - y0);
    const pad = size * 0.06;
    return { box: `${x0 - pad} ${y0 - pad} ${x1 - x0 + 2 * pad} ${y1 - y0 + 2 * pad}`, r: size / 70 }; // r: dot radius in map units
  }, [outline]);
  if (outline.length < 3) return null;
  const { r } = frame;
  const colour = (n: number) => `#${drivers[n]?.team_colour ?? "888"}`;
  const cars = Object.values(locations).filter((l) => !retired(l.driver_number));
  const chosen = cars.find((l) => l.driver_number === selected);
  return (
    <svg className="minimap" role="img" aria-label="Minimappa del circuito" viewBox={frame.box}>
      <Backdrop outline={outline} scene={scene} r={r} />
      {cars
        .filter((l) => l.driver_number !== selected)
        .map((l) => (
          <g key={l.driver_number} className="mm-move" style={{ transform: `translate(${l.x}px, ${-l.y}px)` }}>
            <circle
              className="mm-car"
              r={r}
              fill={colour(l.driver_number)}
              role="button"
              tabIndex={0}
              aria-label={`Seleziona ${drivers[l.driver_number]?.name_acronym ?? l.driver_number}`}
              onClick={() => onPick(l.driver_number)}
              onKeyDown={(e) => e.key === "Enter" && onPick(l.driver_number)}
            />
          </g>
        ))}
      {chosen && (
        <g className="mm-move" style={{ transform: `translate(${chosen.x}px, ${-chosen.y}px)` }}>
          <circle r={r * 3.2} className="mm-halo" />
          <circle r={r * 1.7} fill={colour(chosen.driver_number)} className="mm-dot" />
          <text className="mm-label" y={-r * 3.8} fontSize={r * 2.8} textAnchor="middle">
            {drivers[chosen.driver_number]?.name_acronym ?? chosen.driver_number}
          </text>
        </g>
      )}
    </svg>
  );
}
