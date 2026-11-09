// Race card shown before the start.

import { localStart, place, weatherText } from "../../lib/raceText";
import type { RaceCard, Weather } from "../../types/race";

export function RaceCardScreen({ card, weather }: { card: RaceCard; weather: Weather | null }) {
  const w = weather ?? card.weather;
  return (
    <div className="race-card">
      <h2>
        {card.meeting_name ?? "Gran Premio"} {card.year}
      </h2>
      <p className="place">{place(card)}</p>
      <dl>
        <div>
          <dt>Partenza</dt>
          <dd>
            {localStart(card)} <small>ora locale</small>
          </dd>
        </div>
        {w && (
          <div>
            <dt>Meteo</dt>
            <dd>{weatherText(w)}</dd>
          </div>
        )}
        {card.laps && (
          <div>
            <dt>Giri</dt>
            <dd>{card.laps}</dd>
          </div>
        )}
      </dl>
    </div>
  );
}
