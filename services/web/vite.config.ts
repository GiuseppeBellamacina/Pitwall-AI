import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// dev: proxy API and WebSocket to the gateway in Docker
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:3000", "/ws": { target: "ws://localhost:3000", ws: true } } },
});
