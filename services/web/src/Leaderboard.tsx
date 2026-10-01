import type { Driver, Insight } from "./live";
import { fmtGap, fmtLap } from "./live";

const TYRE: Record<string, string> = { SOFT: "#e10600", MEDIUM: "#ffd12e", HARD: "#f0f0f0", INTERMEDIATE: "#43b02a", WET: "#0067ad" };

export default function Leaderboard({ insights, drivers, selected, onSelect }: {
  insights: Record<number, Insight>; drivers: Record<number, Driver>; selected: number | null; onSelect: (n: number) => void;
}) {
  const rows = Object.values(insights).filter((r) => r.pos).sort((a, b) => a.pos - b.pos);
  const fastest = Math.min(...rows.map((r) => r.best ?? Infinity));
  return (
    <table className="tower">
      <thead>
        <tr><th>P</th><th>Pilota</th><th>Gap</th><th>Int</th><th>Gomma</th><th>Ultimo</th><th title="Probabilità di pit stop">Pit %</th><th></th></tr>
      </thead>
      <tbody>
        {rows.map((r) => {
          const d = drivers[r.driver_number];
          return (
            <tr key={r.driver_number} className={r.driver_number === selected ? "sel" : ""} onClick={() => onSelect(r.driver_number)}>
              <td className="pos">{r.pos}</td>
              <td><span className="bar" style={{ background: `#${d?.team_colour}` }} />{d?.name_acronym ?? r.driver_number}</td>
              <td className="num">{fmtGap(r.gap)}</td>
              <td className="num">{r.interval == null ? "–" : `+${r.interval.toFixed(1)}`}</td>
              <td>
                <span className="tyre" style={{ borderColor: TYRE[r.compound] ?? "#666" }}>{r.compound?.[0] ?? "?"}</span>
                <span className="dim">{r.tyre_age}</span>
              </td>
              <td className={`num ${r.best === fastest ? "purple" : ""}`}>{fmtLap(r.last)}</td>
              <td><div className="prob"><div style={{ width: `${(r.pit_prob ?? 0) * 100}%` }} /></div></td>
              <td className="tags">
                {r.undercut && <span className="tag uc">UNDERCUT</span>}
                {(r.deg ?? 0) > 0.1 && <span className="tag deg">DEG</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
