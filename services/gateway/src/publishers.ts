import { server } from "./server";
import { locations, S, telemetry, viewOf } from "./state/store";

/** Timers that push the conflated high-rate data to every connected client. */
export function startPublishers() {
  setInterval(() => {
    // every 200 ms: batched positions, telemetry and ghosts (latest value per driver)
    if (!locations.size || S.life.session == null) return;
    const view = viewOf(S.life.session);
    server.publish("live", JSON.stringify({ topic: "f1.location", data: [...locations.values()] }));
    server.publish("live", JSON.stringify({ topic: "f1.telemetry", data: [...telemetry.values()] }));
    server.publish(
      "live",
      JSON.stringify({
        topic: "ghost",
        data: view.ghosts
          .drivers()
          .map((n) => view.ghosts.position(n))
          .filter(Boolean),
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
