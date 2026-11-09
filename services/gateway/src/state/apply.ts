import { locations, MAX_SAMPLES, MOVED, suspended, telemetry } from "./store";
import type { View } from "./types";

const push = (arr: any[], v: any, max: number) => {
  arr.push(v);
  if (arr.length > max) arr.shift();
};

/** Updates the session's view with a Kafka message; true when it must be forwarded to the UI as is. */
export function apply(topic: string, v: any, view: View, current: boolean) {
  switch (topic) {
    case "f1.drivers":
      view.drivers[v.driver_number] = v;
      break;
    case "f1.insights":
      view.insights[v.driver_number] = v;
      break;
    case "f1.commentary":
      push(view.commentary, v, 40);
      break;
    case "f1.race_control":
      push(view.raceControl, v, 20);
      break;
    case "f1.weather":
      view.weather = v;
      break;
    case "f1.timing":
      if (v.type === "lap" && v.date_start) view.ghosts.addLap(v.driver_number, Date.parse(v.date_start), v.lap_duration, v.is_pit_out_lap);
      return false;
    case "f1.telemetry":
      if (current) telemetry.set(v.driver_number, v);
      return false;
    case "f1.location":
      view.ghosts.addLocation(v.driver_number, Date.parse(v.date), v.x, v.y);
      view.locations[v.driver_number] = v;
      {
        const ref = view.still[v.driver_number],
          t = Date.parse(v.date);
        if (!ref || suspended(view) || Math.hypot(v.x - ref.x, v.y - ref.y) > MOVED) view.still[v.driver_number] = { x: v.x, y: v.y, t };
      }
      view.trackDriver ??= v.driver_number;
      if (v.driver_number === view.trackDriver && view.track.length < 1500) view.track.push([v.x, v.y, v.z]);
      if (current) {
        const batch = locations.get(v.driver_number) ?? [];
        batch.push(v);
        if (batch.length > MAX_SAMPLES) batch.shift();
        locations.set(v.driver_number, batch);
      }
      return false; // sent in batches by the timer
  }
  return current;
}
