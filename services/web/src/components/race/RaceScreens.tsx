// Picks the screen that goes with the race phase.

import { useCountdown } from "../../hooks/useCountdown";
import type { Driver, Lifecycle, Weather } from "../../types/race";
import { BigLights } from "./BigLights";
import { FLAG_MS, GO_MS } from "./constants";
import { Flag } from "./Flag";
import { RaceCardScreen } from "./RaceCardScreen";
import { Winner } from "./Winner";

/** Overlay following the lifecycle: race card and lights, lights out, chequered flag, winner screen (hides the map). */
export default function RaceScreens({
  life,
  weather,
  drivers,
}: {
  life: Lifecycle;
  weather: Weather | null;
  drivers: Record<number, Driver>;
}) {
  const left = useCountdown(
    life.phase === "prestart"
      ? (life.startAt ?? null)
      : life.phase === "racing"
        ? life.seenAt + GO_MS
        : life.phase === "finished"
          ? life.seenAt + FLAG_MS
          : null,
  );
  if (life.phase === "idle") return null;
  if (life.phase === "prestart" && life.card) {
    return (
      <div className="race-screen prestart">
        <RaceCardScreen card={life.card} weather={weather} />
        {life.startAt == null ? (
          <p className="countdown">Preparo la gara e l'analisi in tempo reale…</p>
        ) : left != null && left <= 5 ? (
          <BigLights lit={6 - left} out={false} />
        ) : (
          <p className="countdown">
            Partenza tra <b>{left ?? "…"}</b> s
          </p>
        )}
      </div>
    );
  }
  if (life.phase === "racing")
    return left ? (
      <div className="race-screen lights-out">
        <BigLights lit={0} out />
        <p className="go">Via!</p>
      </div>
    ) : null;
  if (life.phase === "finished")
    return left ? (
      <div className="race-screen chequer">
        <Flag />
      </div>
    ) : (
      <div className="race-screen done">
        <Winner life={life} drivers={drivers} />
      </div>
    );
  return null;
}
