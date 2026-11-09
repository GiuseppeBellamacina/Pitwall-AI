import { useState } from "react";
import { fmtGap, fmtLap } from "../lib/format";
import { retired } from "../lib/motion";
import { findBattles, predictedOrder } from "../lib/strategy";
import type { Driver, Insight } from "../types/race";

const TYRE: Record<string, string> = { SOFT: "#ff4d3d", MEDIUM: "#ffd400", HARD: "#ecebe4", INTERMEDIATE: "#3ccf6e", WET: "#3d8bff" };

type Props = {
  insights: Record<number, Insight>;
  drivers: Record<number, Driver>;
  selected: number | null;
  onSelect: (n: number) => void;
  raceLaps: number;
  pitLoss: number;
};

export default function Tower({ insights, drivers, selected, onSelect, raceLaps, pitLoss }: Props) {
  const [mode, setMode] = useState<"live" | "pred">("live");
  const live = Object.values(insights)
    .filter((r) => r.pos)
    .sort((a, b) => a.pos - b.pos);
  const pred = predictedOrder(insights, raceLaps, pitLoss);
  const order =
    mode === "live"
      ? live.map((r) => ({ r, pos: r.pos, delta: 0 }))
      : pred.map((p) => ({ r: insights[p.driver_number], pos: p.pos, delta: p.delta }));
  const duels = findBattles(insights);
  const fight = new Set(duels.flatMap((b) => [b.attacker, b.defender]));
  const fastest = Math.min(...live.map((r) => r.best ?? Infinity));

  return (
    <section className="tower" aria-label="Classifica">
      <div className="tower-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={mode === "live"} onClick={() => setMode("live")}>
          Classifica live
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === "pred"}
          onClick={() => setMode("pred")}
          title="Proiezione da passo, degrado e soste mancanti"
        >
          Arrivo previsto
        </button>
      </div>
      <div className="tower-head" aria-hidden>
        <span>Pos</span>
        <span>Pilota</span>
        <span>{mode === "live" ? "Distacco" : "Variazione"}</span>
        <span>Gomma</span>
        <span>Ultimo giro</span>
        <span>Pit</span>
      </div>
      <ol className="tower-rows" aria-busy={live.length === 0}>
        {live.length === 0 &&
          Array.from(
            { length: 20 },
            (
              _,
              i, // skeleton until the first insights arrive
            ) => (
              <li key={i}>
                <div className="row skeleton" aria-hidden>
                  <span className="pos">{i + 1}</span>
                  <span className="bone" />
                </div>
              </li>
            ),
          )}
        {order.map(({ r, pos, delta }) => {
          const d = drivers[r.driver_number];
          const sel = r.driver_number === selected;
          const out = retired(r.driver_number); // off the map: marked in red here
          return (
            <li key={r.driver_number}>
              <button
                type="button"
                className={`row ${sel ? "sel" : ""} ${out ? "out" : ""} ${fight.has(r.driver_number) ? "fight" : ""}`}
                onClick={() => onSelect(r.driver_number)}
                aria-pressed={sel}
                title={
                  out
                    ? `${d?.full_name ?? r.driver_number}: ritirato (fermo da oltre 2 minuti)`
                    : sel
                      ? "Clicca di nuovo per smettere di seguirlo"
                      : `Segui ${d?.full_name ?? r.driver_number}`
                }
              >
                <span className="pos">{pos}</span>
                <span className="who" style={{ ["--team" as string]: `#${d?.team_colour ?? "888"}` }}>
                  <b>{d?.name_acronym ?? r.driver_number}</b>
                </span>
                <span className="gap" title={r.interval != null && r.pos > 1 ? `${r.interval.toFixed(1)}s dall'auto davanti` : undefined}>
                  {out ? (
                    "RIT"
                  ) : mode === "live" ? (
                    r.pos === 1 ? (
                      "Leader"
                    ) : (
                      fmtGap(r.gap, r.gap_laps)
                    )
                  ) : (
                    <i className={delta > 0 ? "up" : delta < 0 ? "down" : ""}>{delta > 0 ? `▲${delta}` : delta < 0 ? `▼${-delta}` : "="}</i>
                  )}
                </span>
                <span className="tyre">
                  <i style={{ borderColor: TYRE[r.compound] ?? "#666" }}>{r.compound?.[0] ?? "?"}</i>
                  {r.tyre_age}
                </span>
                <span
                  className={`last ${r.best != null && r.best === fastest ? "best" : ""}`}
                  title={r.best != null && r.best === fastest ? "Giro più veloce della gara" : undefined}
                >
                  {fmtLap(r.best != null && r.best === fastest ? r.best : r.last)}
                </span>
                <span className="pit" title={`Probabilità di sosta ${Math.round((r.pit_prob ?? 0) * 100)}%`}>
                  <i style={{ width: `${(r.pit_prob ?? 0) * 100}%` }} />
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <p className="tower-foot">
        {live.length === 0 ? "In attesa dei primi tempi dal server…" : null}
        {live.length > 0 && duels.length ? `${duels.length} ${duels.length === 1 ? "duello" : "duelli"} in zona DRS. ` : ""}
        {live.length > 0 && "Clicca un pilota per seguirlo in 3D."}
      </p>
    </section>
  );
}
