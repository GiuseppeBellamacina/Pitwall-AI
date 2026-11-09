import type { WebSocketHandler } from "bun";
import { snapshot } from "./state/store";

export const uiClients = new Set<unknown>(); // open WebSockets: the replayer holds the race until one UI is on screen

/** Every client joins the "live" topic and starts from a snapshot of the current session. */
export const websocket: WebSocketHandler<undefined> = {
  perMessageDeflate: true, // JSON batches compress well: less bandwidth when the UI is remote
  open(ws) {
    uiClients.add(ws);
    ws.subscribe("live");
    ws.send(JSON.stringify({ topic: "snapshot", data: snapshot() }));
  },
  close(ws) {
    uiClients.delete(ws);
  },
  message() {},
};
