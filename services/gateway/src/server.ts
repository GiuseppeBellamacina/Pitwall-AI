import { PORT } from "./config";
import { handle } from "./http/routes";
import { websocket } from "./ws";

/** Starts listening as soon as it is imported, so /health answers while Kafka is still connecting. */
export const server = Bun.serve({ port: PORT, fetch: handle, websocket });
