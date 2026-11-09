// Winner screen between two races.

import { useCountdown } from "../../hooks/useCountdown";
import { fmtLap } from "../../lib/format";
import { localStart, place } from "../../lib/raceText";
import type { Driver, Lifecycle, ResultRow } from "../../types/race";

export function Winner({ life, drivers }: { life: Lifecycle; drivers: Record<number, Driver> }) {
  const next = useCountdown(life.nextAt ?? null);
  const rows = life.results?.classification ?? [];
  const [win, ...podium] = rows.slice(0, 3);
  const name = (r: { driver_number: number; name?: string; acronym?: string }) =>
    r.name ?? drivers[r.driver_number]?.full_name ?? r.acronym ?? `#${r.driver_number}`;
  const colour = (r: { driver_number: number; colour?: string }) => `#${r.colour ?? drivers[r.driver_number]?.team_colour ?? "888"}`;
  const fl = life.results?.fastest_lap;
  return (
    <div className="winner">
      {win ? (
        <>
          <p className="winner-gp">{life.card?.meeting_name ?? "Gran Premio"}: vince</p>
          <h2 style={{ borderColor: colour(win) }}>{name(win)}</h2>
          <p className="winner-team">{win.team}</p>
          <ol className="podium" start={2}>
            {podium.map((r: ResultRow) => (
              <li key={r.driver_number} style={{ borderColor: colour(r) }}>
                <b>{name(r)}</b> {r.team}
              </li>
            ))}
          </ol>
          {fl && (
            <p className="fastest">
              Giro più veloce: <b>{fl.acronym ?? `#${fl.driver_number}`}</b> {fmtLap(fl.time)}
            </p>
          )}
        </>
      ) : (
        <h2>Gara conclusa</h2>
      )}
      {life.next && (
        <div className="next">
          <p>
            Prossima gara: <b>{life.next.meeting_name}</b>, {place(life.next)}, {localStart(life.next)}
          </p>
          <p className="next-in">{next ? `Si parte tra ${next} s` : "Si parte…"}</p>
        </div>
      )}
    </div>
  );
}
