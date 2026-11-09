import { useEffect } from "react";
import { sound } from "../audio/sound";
import type { Lifecycle } from "../types/race";
import { useCountdown } from "./useCountdown";

/** The sounds of the race lifecycle: a beep for each start light, the roar at lights out, the fanfare at the chequered flag.
 * Only for what happens while the page is open: a page opened mid-race (`seenAt` 0) stays quiet, as the animations do. */
export function useRaceCues(life: Lifecycle) {
  const left = useCountdown(life.phase === "prestart" ? (life.startAt ?? null) : null);
  useEffect(() => {
    if (life.phase === "prestart" && left != null && left >= 1 && left <= 5) sound.lightOn(6 - left); // the same count as the lights on screen
  }, [left, life.phase]);
  useEffect(() => {
    if (life.seenAt <= 0) return;
    if (life.phase === "racing") sound.lightsOut();
    if (life.phase === "finished") sound.chequered();
  }, [life.phase, life.seenAt]);
}
