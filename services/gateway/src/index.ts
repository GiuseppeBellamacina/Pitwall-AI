// Gateway / BFF: Kafka -> in-memory views per session (state/) -> WebSocket; /api/ask is request-reply over Kafka,
// /api/history queries ES, scene/GLB/audio are proxied from geo and tts. The current session follows f1.session.
import { producer } from "./kafka/client";
import { startConsumer } from "./kafka/consumer";
import { preloadLifecycle } from "./kafka/preload";
import { startPublishers } from "./publishers";
import "./server"; // listens right away: /health must answer while Kafka connects

startPublishers();
await producer.connect();
await preloadLifecycle();
await startConsumer();
console.log("gateway on :3000");
