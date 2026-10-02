// Ghost lap: per ogni pilota registra la traiettoria del suo giro migliore e, durante il giro in corso,
// restituisce dove sarebbe il "fantasma" e il delta live (negativo = più veloce del best). Tutto in tempo-evento.
type P = { t: number; x: number; y: number };

export class Ghosts {
  private buf = new Map<number, P[]>();                       // campioni recenti (t in ms)
  private best = new Map<number, { dur: number; pts: P[] }>(); // giro migliore (t in s dall'inizio giro)
  private lapStart = new Map<number, number>();               // inizio del giro in corso (ms)

  addLocation(n: number, t: number, x: number, y: number) {
    const b = this.buf.get(n) ?? [];
    b.push({ t, x, y });
    while (b.length && b[0].t < t - 360_000) b.shift(); // tiene ~6 minuti
    this.buf.set(n, b);
  }

  /** Giro completato: il successivo inizia ora; se è il migliore (e pulito) ne salva la traiettoria. */
  addLap(n: number, start: number, dur: number | null, pitOut: boolean) {
    if (!dur) return;
    const end = start + dur * 1000;
    this.lapStart.set(n, end);
    const cur = this.best.get(n);
    if (pitOut || (cur && cur.dur <= dur)) return;
    const pts = (this.buf.get(n) ?? []).filter((p) => p.t >= start && p.t <= end).map((p) => ({ t: (p.t - start) / 1000, x: p.x, y: p.y }));
    if (pts.length > 50) this.best.set(n, { dur, pts });
  }

  position(n: number) {
    const best = this.best.get(n), ls = this.lapStart.get(n), last = this.buf.get(n)?.at(-1);
    if (!best || ls == null || !last) return null;
    const el = (last.t - ls) / 1000;
    if (el < 0 || el > best.dur * 1.3) return null; // giro lento (box, safety car): niente ghost
    const pts = best.pts;
    let k = pts.findIndex((p) => p.t >= el);
    if (k <= 0) k = k === 0 ? 1 : pts.length - 1;
    const a = pts[k - 1], b = pts[k], u = Math.min(1, Math.max(0, (el - a.t) / (b.t - a.t || 1)));
    // delta: tempo del best nel punto della traiettoria più vicino a dove l'auto è adesso
    let near = pts[0], nd = Infinity;
    for (const p of pts) { const d = (p.x - last.x) ** 2 + (p.y - last.y) ** 2; if (d < nd) { nd = d; near = p; } }
    const delta = el - near.t;
    if (Math.abs(delta) > 6) return null; // giro non confrontabile (uscita box, traffico, bandiere)
    return { driver_number: n, x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u, delta: +delta.toFixed(2) };
  }

  drivers() { return [...this.best.keys()]; }
}
