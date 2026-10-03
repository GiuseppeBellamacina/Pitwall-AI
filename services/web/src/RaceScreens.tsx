import type { Driver, Lifecycle, RaceCard, ResultRow, Weather } from "./live";
import { fmtLap } from "./live";
import { useCountdown } from "./Screens";

/** How long the chequered flag waves before the winner screen replaces the map (ms). */
export const FLAG_MS = 5000;
/** How long the dark lights and "Via!" stay on screen after the start (ms). */
const GO_MS = 2500;

/**
 * Local date and time of the race at the circuit, from the UTC start and OpenF1's GMT offset ("02:00:00").
 * @returns e.g. "domenica 26 maggio 2024, 15:03"
 */
export function localStart(card: RaceCard) {
  const [h = "0", m = "0"] = (card.gmt_offset ?? "0:0").split(":");
  const sign = h.startsWith("-") ? -1 : 1;
  const t = new Date(Date.parse(card.date_start) + sign * (Math.abs(+h) * 60 + +m) * 60_000);
  return t.toLocaleString("it-IT", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

/** Place line: "Monaco, Monaco" / "Imola, Italia". */
const place = (c: RaceCard) => [c.circuit ?? c.location, c.country].filter(Boolean).join(", ");

/** Weather summary in Italian (air, track, humidity, wind, rain). */
export function weatherText(w: Weather) {
  const parts = [`aria ${Math.round(w.air_temperature)}°`, `pista ${Math.round(w.track_temperature)}°`];
  if (w.humidity != null) parts.push(`umidità ${Math.round(w.humidity)}%`);
  if (w.wind_speed != null) parts.push(`vento ${Math.round(w.wind_speed * 3.6)} km/h`);
  parts.push(w.rainfall ? "pioggia" : "asciutto");
  return parts.join(", ");
}

/**
 * The five start lights at full size: `lit` red lights, or all dark with "Via!" at lights out.
 * @param lit number of red lights on (0-5)
 * @param out lights out: the race has started
 */
function BigLights({ lit, out }: { lit: number; out: boolean }) {
  return (
    <div className={`big-lights ${out ? "out" : ""}`} role="img" aria-label={out ? "Semaforo spento: via!" : `${lit} luci rosse accese`}>
      {[0, 1, 2, 3, 4].map((i) => <span key={i}><i className={!out && i < lit ? "on" : ""} /><i className={!out && i < lit ? "on" : ""} /></span>)}
    </div>
  );
}

/** Race card shown before the start: grand prix, place, local date/time, weather, laps. */
function Card({ card, weather }: { card: RaceCard; weather: Weather | null }) {
  const w = weather ?? card.weather;
  return (
    <div className="race-card">
      <h2>{card.meeting_name ?? "Gran Premio"} {card.year}</h2>
      <p className="place">{place(card)}</p>
      <dl>
        <div><dt>Partenza</dt><dd>{localStart(card)} <small>ora locale</small></dd></div>
        {w && <div><dt>Meteo</dt><dd>{weatherText(w)}</dd></div>}
        {card.laps && <div><dt>Giri</dt><dd>{card.laps}</dd></div>}
      </dl>
    </div>
  );
}

/** The chequered flag waving: columns of squares moving with a phase delay. */
function Flag() {
  return (
    <div className="flag-wave" role="img" aria-label="Bandiera a scacchi">
      <span className="pole" />
      <div className="cloth">
        {Array.from({ length: 12 }, (_, c) => <i key={c} style={{ animationDelay: `${-c * 0.09}s` }} className={c % 2 ? "odd" : ""} />)}
      </div>
    </div>
  );
}

/** Winner, podium, fastest lap and the next race with its countdown. */
function Winner({ life, drivers }: { life: Lifecycle; drivers: Record<number, Driver> }) {
  const next = useCountdown(life.nextAt ?? null);
  const rows = life.results?.classification ?? [];
  const [win, ...podium] = rows.slice(0, 3);
  const name = (r: { driver_number: number; name?: string; acronym?: string }) => r.name ?? drivers[r.driver_number]?.full_name ?? r.acronym ?? `#${r.driver_number}`;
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
            {podium.map((r: ResultRow) => <li key={r.driver_number} style={{ borderColor: colour(r) }}><b>{name(r)}</b> {r.team}</li>)}
          </ol>
          {fl && <p className="fastest">Giro più veloce: <b>{fl.acronym ?? `#${fl.driver_number}`}</b> {fmtLap(fl.time)}</p>}
        </>
      ) : <h2>Gara conclusa</h2>}
      {life.next && (
        <div className="next">
          <p>Prossima gara: <b>{life.next.meeting_name}</b>, {place(life.next)}, {localStart(life.next)}</p>
          <p className="next-in">{next ? `Si parte tra ${next} s` : "Si parte…"}</p>
        </div>
      )}
    </div>
  );
}

/**
 * Overlay driven by the race lifecycle: race card with countdown and start lights before the start,
 * lights out at the start, chequered flag and then the winner screen (which hides the map) at the end.
 * @returns the overlay, or null during the race
 */
export default function RaceScreens({ life, weather, drivers }: { life: Lifecycle; weather: Weather | null; drivers: Record<number, Driver> }) {
  const left = useCountdown(life.phase === "prestart" ? life.startAt ?? null
    : life.phase === "racing" ? life.seenAt + GO_MS : life.phase === "finished" ? life.seenAt + FLAG_MS : null);
  if (life.phase === "idle") return null;
  if (life.phase === "prestart" && life.card) {
    return (
      <div className="race-screen prestart">
        <Card card={life.card} weather={weather} />
        {left === 0 ? <p className="countdown">Preparo l'analisi in tempo reale: la gara parte tra poco…</p>
          : left != null && left <= 5 ? <BigLights lit={6 - left} out={false} />
          : <p className="countdown">Partenza tra <b>{left ?? "…"}</b> s</p>}
      </div>
    );
  }
  if (life.phase === "racing") return left ? <div className="race-screen lights-out"><BigLights lit={0} out /><p className="go">Via!</p></div> : null;
  if (life.phase === "finished") return left ? <div className="race-screen chequer"><Flag /></div> : <div className="race-screen done"><Winner life={life} drivers={drivers} /></div>;
  return null;
}
