import { GEO, IMMUTABLE, TTS } from "../config";
import { S } from "../state/store";
import { uiClients } from "../ws";
import { ask } from "./ask";
import { authorized } from "./auth";
import { history } from "./history";
import { proxy } from "./proxy";
import { audioName, cleanHistory } from "./validate";

/** Every HTTP route of the gateway: API for the UI, proxies to geo/tts, and the built UI itself. */
export async function handle(req: Request, srv: { upgrade(req: Request): boolean }) {
  const url = new URL(req.url);
  if (url.pathname === "/health") return Response.json({ ok: true }); // container healthcheck: never behind auth
  if (!authorized(req))
    return new Response("Autenticazione richiesta", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="PitWall"' } });
  if (url.pathname === "/ui") return Response.json({ clients: uiClients.size }); // polled by the replayer (race gate), which sends BASIC_AUTH
  if (url.pathname === "/ws") return srv.upgrade(req) ? undefined : new Response("upgrade failed", { status: 400 });
  if (url.pathname === "/api/ask" && req.method === "POST") {
    const body = await req.json().catch(() => null);
    return ask(body?.question, cleanHistory(body?.history));
  }
  if (url.pathname === "/api/history") return history(Number(url.searchParams.get("driver")), S.life.session);
  // the scene follows the current session (always revalidated); versioned assets (?session=&v=) are immutable
  if (url.pathname === "/api/scene")
    return proxy(`${GEO}/scene.json?session=${encodeURIComponent(url.searchParams.get("session") ?? S.life.session ?? "")}`, {
      gzip: true,
      cache: "no-cache",
    });
  if (url.pathname === "/api/buildings.glb") return proxy(`${GEO}/buildings.glb${url.search}`, { gzip: true, cache: IMMUTABLE });
  if (url.pathname === "/api/satellite.jpg") return proxy(`${GEO}/satellite.jpg${url.search}`, { cache: IMMUTABLE });
  if (url.pathname === "/api/satellite-low.jpg") return proxy(`${GEO}/satellite-low.jpg${url.search}`, { cache: IMMUTABLE });
  if (url.pathname.startsWith("/api/audio/")) {
    const name = audioName(url.pathname);
    return name ? proxy(`${TTS}/${name}`, { cache: IMMUTABLE }) : new Response(null, { status: 404 });
  }
  const file = Bun.file(`public${url.pathname === "/" ? "/index.html" : url.pathname}`);
  return new Response((await file.exists()) ? file : Bun.file("public/index.html"));
}
