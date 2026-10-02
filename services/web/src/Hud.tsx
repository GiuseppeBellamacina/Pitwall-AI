import type { Driver, Ghost, Insight, Telemetry } from "./live";

/**
 * Onboard overlay for the followed driver: speed, gear, RPM, pedals, DRS and delta to their best lap.
 * @param t latest telemetry (nothing is rendered without it)
 * @param d driver info
 * @param ins driver insight (position)
 * @param ghost ghost-lap delta, if available
 */
export default function Hud({ t, d, ins, ghost }: { t?: Telemetry; d?: Driver; ins?: Insight; ghost?: Ghost }) {
  if (!t) return null;
  const drs = t.drs >= 10;
  return (
    <aside className="hud" aria-label={`Onboard ${d?.full_name ?? ""}`}>
      <div className="hud-who" style={{ ["--team" as string]: `#${d?.team_colour ?? "888"}` }}>
        <b>{d?.name_acronym}</b>{ins?.pos ? <span>P{ins.pos}</span> : null}
      </div>
      <div className="hud-speed"><b>{t.speed}</b><small>km/h</small></div>
      <div className="hud-gear" aria-label={`Marcia ${t.n_gear}`}>{t.n_gear || "N"}</div>
      <div className="hud-bars">
        <span className="rpm" title={`${t.rpm} giri/min`}><i style={{ width: `${Math.min(100, (t.rpm / 12500) * 100)}%` }} /></span>
        <span className="thr" title={`Acceleratore ${t.throttle}%`}><i style={{ width: `${t.throttle}%` }} /></span>
        <span className="brk" title={t.brake ? "Freno" : "Nessuna frenata"}><i style={{ width: t.brake ? "100%" : "0%" }} /></span>
      </div>
      <div className={`hud-drs ${drs ? "on" : ""}`}>DRS</div>
      {ghost && (
        <div className={`hud-delta ${ghost.delta <= 0 ? "faster" : "slower"}`} title="Delta sul suo giro migliore">
          {ghost.delta > 0 ? "+" : ""}{ghost.delta.toFixed(2)}
        </div>
      )}
    </aside>
  );
}
