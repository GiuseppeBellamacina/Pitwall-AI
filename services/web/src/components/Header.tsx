import { localStart, weatherText } from "../lib/raceText";
import { neutralization, redFlag } from "../lib/strategy";
import type { RaceCard, Weather } from "../types/race";

type Props = {
  title: string;
  lap: number;
  raceLaps: number;
  card?: RaceCard;
  raceControl: { message: string }[];
  weather: Weather | null;
  connected: boolean;
};

/** Top bar: race, lap, flags, last race control message, start time, weather, connection. */
export default function Header({ title, lap, raceLaps, card, raceControl, weather, connected }: Props) {
  const neutral = neutralization(raceControl);
  const rc = raceControl.at(-1);
  return (
    <header className="bar">
      <h1>PitWall</h1>
      <p className="race">
        {title}
        <span className="lap">
          Giro <b>{lap}</b>
          {raceLaps ? <>/{raceLaps}</> : null}
        </span>
      </p>
      {redFlag(raceControl) && <p className="flag red">Bandiera rossa: gara sospesa</p>}
      {neutral && <p className="flag sc">{neutral === "sc" ? "Safety car" : "Virtual safety car"}</p>}
      <p className="rc" title="Ultimo messaggio della direzione gara">
        {rc?.message}
      </p>
      {card && (
        <p className="where" title="Data e ora locali del via">
          {card.location}, {localStart(card)}
        </p>
      )}
      {weather && <p className="wx">{weatherText(weather)}</p>}
      <p className={`conn ${connected ? "on" : ""}`}>{connected ? "In diretta dal replay" : "Riconnessione…"}</p>
    </header>
  );
}
