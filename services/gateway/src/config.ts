// Settings of the gateway, read once from the environment.
export const PORT = 3000;
export const KAFKA_BROKER = process.env.KAFKA ?? "kafka:9092";
export const GEO = process.env.GEO ?? "http://geo:8000";
export const TTS = process.env.TTS ?? "http://tts:8000";
export const ES = process.env.ES ?? "http://elasticsearch:9200";

// Optional HTTP Basic auth ("user:password") for a server reachable from the internet; unset = open (LAN/Tailscale).
export const AUTH = process.env.BASIC_AUTH ? `Basic ${Buffer.from(process.env.BASIC_AUTH).toString("base64")}` : null;

export const IMMUTABLE = "public, max-age=31536000, immutable";
export const MAX_QUESTION = 500;
