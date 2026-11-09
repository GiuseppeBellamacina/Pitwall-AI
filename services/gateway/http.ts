// HTTP helpers of the gateway: Basic auth, input validation, proxy to internal services and the ES history query.
import { timingSafeEqual } from "node:crypto";

const ES = process.env.ES ?? "http://elasticsearch:9200";
// Optional HTTP Basic auth ("user:password") for a server reachable from the internet; unset = open (LAN/Tailscale).
const AUTH = process.env.BASIC_AUTH ? `Basic ${Buffer.from(process.env.BASIC_AUTH).toString("base64")}` : null;

export const IMMUTABLE = "public, max-age=31536000, immutable";
export const MAX_QUESTION = 500;

/** A usable question: non-empty text of at most MAX_QUESTION characters. */
export const validQuestion = (q: unknown): q is string => typeof q === "string" && q.trim() !== "" && q.length <= MAX_QUESTION;

/** Last chat turns for the engineer ("di che squadra è?" needs the previous question): at most 6, plain text, bounded. */
export function cleanHistory(h: unknown): { role: "user" | "assistant"; content: string }[] {
  if (!Array.isArray(h)) return [];
  return h
    .filter((m) => (m?.role === "user" || m?.role === "assistant") && typeof m.content === "string" && m.content.trim())
    .slice(-6)
    .map((m) => ({ role: m.role, content: m.content.slice(0, MAX_QUESTION) }));
}

/** File name of a generated wav (what the tts creates), or null: nothing else is forwarded to the tts. */
export const audioName = (pathname: string) => /^\/api\/audio\/([0-9a-f]{12}\.wav)$/.exec(pathname)?.[1] ?? null;

/** Constant-time Basic auth check; browsers resend the credentials on the WebSocket upgrade too. */
export function authorized(req: Request) {
  if (!AUTH) return true;
  const got = Buffer.from(req.headers.get("authorization") ?? "");
  const want = Buffer.from(AUTH);
  return got.length === want.length && timingSafeEqual(got, want);
}

/** Proxies an internal service so the browser only talks to the gateway. */
export async function proxy(target: string, opts: { gzip?: boolean; cache?: string } = {}) {
  const r = await fetch(target).catch(() => null);
  if (!r?.ok) return new Response(null, { status: r?.status ?? 502 });
  const headers: Record<string, string> = {
    "Content-Type": r.headers.get("Content-Type") ?? "application/octet-stream",
    "Cache-Control": opts.cache ?? "no-cache",
  };
  if (!opts.gzip) return new Response(r.body, { headers });
  return new Response(Bun.gzipSync(new Uint8Array(await r.arrayBuffer())), { headers: { ...headers, "Content-Encoding": "gzip" } });
}

/** Lap history of a driver for a session, from Elasticsearch (daily indices). */
export async function history(driver: number, session: number | null) {
  const r = await fetch(`${ES}/f1-timing-*/_search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      size: 100,
      sort: [{ lap_number: "asc" }],
      _source: ["lap_number", "lap_duration", "is_pit_out_lap"],
      collapse: { field: "lap_number" }, // the same race may be indexed more than once (playlist loop)
      query: { bool: { filter: [{ term: { type: "lap" } }, { term: { driver_number: driver } }, { term: { session_key: session } }] } },
    }),
  })
    .then((r) => r.json())
    .catch(() => null);
  return Response.json((r?.hits?.hits ?? []).map((h: any) => h._source));
}
