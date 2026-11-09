import { server } from "./server";
import { locations, S, telemetry, viewOf } from "./state/store";

/** Timers that push the conflated high-rate data to every connected client. */
export function startPublishers() {
  setInterval(() => {
    // every 200 ms: the positions of the interval (all of them), telemetry and ghosts (latest value per driver)
    if (!locations.size || S.life.session == null) return;
    const view = viewOf(S.life.session);
    const batch = [...locations.values()].flat();
    server.publish("live", JSON.stringify({ topic: "f1.location", data: batch }));
    server.publish("live", JSON.stringify({ topic: "f1.telemetry", data: [...telemetry.values()] }));
    server.publish(
      "live",
      JSON.stringify({
        topic: "ghost",
        // one ghost point per car sample: the UI interpolates the ghost like the cars
        data: batch.flatMap((l) => {
          const ghost = view.ghosts.position(l.driver_number, { t: Date.parse(l.date), x: l.x, y: l.y });
          return ghost ? [ghost] : [];
        }),
      }),
    );
    locations.clear();
    telemetry.clear();
  }, 200);

  setInterval(() => {
    // every 2 s while it grows: the fallback circuit trace (a client may have connected before it existed)
    if (S.life.session == null) return;
    const track = viewOf(S.life.session).track;
    if (track.length === S.sentTrack) return;
    S.sentTrack = track.length;
    server.publish("live", JSON.stringify({ topic: "track", data: track }));
  }, 2000);
}
