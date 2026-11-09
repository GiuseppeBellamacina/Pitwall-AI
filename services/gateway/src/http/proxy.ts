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
