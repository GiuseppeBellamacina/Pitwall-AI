import { useEffect, useState } from "react";
import { fmtLap } from "../lib/format";
import type { Driver, Insight } from "../types/race";

type Lap = { lap_number: number; lap_duration: number | null; is_pit_out_lap: boolean };

/** Driver card with pace stats and a lap-time chart read from Elasticsearch history (the CQRS query side). */
export default function LapChart({
  driver,
  info,
  insight,
  session,
}: {
  driver: number;
  info?: Driver;
  insight?: Insight;
  session: number | null;
}) {
  const [laps, setLaps] = useState<Lap[]>([]);
  useEffect(() => {
    fetch(`/api/history?driver=${driver}`)
      .then((r) => r.json())
      .then(setLaps)
      .catch(() => {});
  }, [driver, insight?.lap, session]);

  const clean = laps.filter((l) => l.lap_duration && !l.is_pit_out_lap);
  const best = Math.min(...clean.map((l) => l.lap_duration!));
  const pts = clean.filter((l) => l.lap_duration! < best * 1.07);
  const max = Math.max(...pts.map((l) => l.lap_duration!), best + 1);
  const W = 400,
    H = 110,
    maxLap = Math.max(...pts.map((l) => l.lap_number), 10);
  const x = (n: number) => (n / maxLap) * W,
    y = (t: number) => H - ((t - best) / (max - best)) * (H - 10) - 5;

  return (
    <div className="lap-card">
      <div className="driver-head">
        <span className="bar big" style={{ background: `#${info?.team_colour}` }} />
        <b>{info?.full_name ?? `#${driver}`}</b>
        <span className="dim">{info?.team_name}</span>
      </div>
      <div className="stats">
        <div>
          <span className="k">Passo (5 giri)</span>
          {fmtLap(insight?.pace)}
        </div>
        <div>
          <span className="k">Degrado</span>
          {insight?.deg != null ? `${insight.deg > 0 ? "+" : ""}${insight.deg.toFixed(3)} s/giro` : "–"}
        </div>
        <div>
          <span className="k">Best</span>
          {fmtLap(insight?.best)}
        </div>
        <div>
          <span className="k">Pit stop</span>
          {insight?.pits ?? 0}
        </div>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Tempi sul giro">
        <polyline points={pts.map((l) => `${x(l.lap_number)},${y(l.lap_duration!)}`).join(" ")} />
        {pts.map((l) => (
          <circle key={l.lap_number} cx={x(l.lap_number)} cy={y(l.lap_duration!)} r={2.2}>
            <title>{`Giro ${l.lap_number}: ${fmtLap(l.lap_duration)}`}</title>
          </circle>
        ))}
      </svg>
      <p className="note">Tempi dal database storico. Esclusi i giri lenti (box, traffico).</p>
    </div>
  );
}
