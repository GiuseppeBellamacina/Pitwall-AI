import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev (bun run dev) API and WebSocket calls are proxied to the gateway running in Docker.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:3000", "/ws": { target: "ws://localhost:3000", ws: true } } },
});
