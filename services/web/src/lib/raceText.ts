// Text of the race card: local start time, place, weather.

import type { RaceCard, Weather } from "../types/race";

/** Local date and time of the race at the circuit, from the UTC start and OpenF1's GMT offset ("02:00:00"). */
export function localStart(card: RaceCard) {
  const [h = "0", m = "0"] = (card.gmt_offset ?? "0:0").split(":");
  const sign = h.startsWith("-") ? -1 : 1;
  const t = new Date(Date.parse(card.date_start) + sign * (Math.abs(+h) * 60 + +m) * 60_000);
  return t.toLocaleString("it-IT", {
    timeZone: "UTC",
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const place = (c: RaceCard) => [c.circuit ?? c.location, c.country].filter(Boolean).join(", ");

export function weatherText(w: Weather) {
  const parts = [`aria ${Math.round(w.air_temperature)}°`, `pista ${Math.round(w.track_temperature)}°`];
  if (w.humidity != null) parts.push(`umidità ${Math.round(w.humidity)}%`);
  if (w.wind_speed != null) parts.push(`vento ${Math.round(w.wind_speed * 3.6)} km/h`);
  parts.push(w.rainfall ? "pioggia" : "asciutto");
  return parts.join(", ");
}
