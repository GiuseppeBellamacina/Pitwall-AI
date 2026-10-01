import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// in dev (bun run dev) le API e il WebSocket vanno al gateway in Docker
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:3000", "/ws": { target: "ws://localhost:3000", ws: true } } },
});
