import { retired } from "../lib/motion";
import type { Driver, Loc } from "../types/race";

/** 2D SVG map of the circuit and cars from OpenF1 x/y coordinates (y is negated: SVG y grows downward). */
export default function TrackMap({
  outline,
  track,
  locations,
  drivers,
  selected,
}: {
  outline?: number[][];
  track: number[][];
  locations: Record<number, Loc>;
  drivers: Record<number, Driver>;
  selected: number | null;
}) {
  const line = outline?.length ? outline : track;
  const pts = line.length ? line : Object.values(locations).map((l) => [l.x, l.y]);
  if (!pts.length) return <div className="map empty">In attesa della telemetria…</div>;
  const xs = pts.map((p) => p[0]),
    ys = pts.map((p) => -p[1]);
  const pad = 800,
    minX = Math.min(...xs) - pad,
    minY = Math.min(...ys) - pad;
  const w = Math.max(...xs) - minX + pad,
    h = Math.max(...ys) - minY + pad;
  const r = Math.max(w, h) / 90;
  return (
    <svg className="map" role="img" aria-label="Mappa del circuito" viewBox={`${minX} ${minY} ${w} ${h}`}>
      <polyline className="track" points={line.map(([x, y]) => `${x},${-y}`).join(" ")} strokeWidth={r * 0.9} />
      {Object.values(locations)
        .filter((l) => !retired(l.driver_number))
        .map((l) => {
          const d = drivers[l.driver_number];
          const sel = l.driver_number === selected;
          return (
            <g key={l.driver_number} transform={`translate(${l.x},${-l.y})`} className="car">
              <circle r={sel ? r * 1.5 : r} fill={`#${d?.team_colour ?? "888"}`} stroke={sel ? "#fff" : "#0008"} strokeWidth={r * 0.25} />
              <text y={-r * 1.7} fontSize={r * 1.9} textAnchor="middle">
                {d?.name_acronym ?? l.driver_number}
              </text>
            </g>
          );
        })}
    </svg>
  );
}
