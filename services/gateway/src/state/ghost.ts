type P = { t: number; x: number; y: number };

// Best-lap ghost per driver and live delta (negative = faster than the best), all on event time.
export class Ghosts {
  private buf = new Map<number, P[]>(); // recent samples (t in ms)
  private best = new Map<number, { dur: number; pts: P[] }>(); // best lap (t in s from lap start)
  private lapStart = new Map<number, number>(); // start of the current lap (ms)

  /** Buffers a location sample, keeping about 6 minutes of history. */
  addLocation(n: number, t: number, x: number, y: number) {
    const b = this.buf.get(n) ?? [];
    b.push({ t, x, y });
    while (b.length && b[0].t < t - 360_000) b.shift();
    this.buf.set(n, b);
  }

  /** Registers a completed lap: the next one starts now; if it is a clean new best, stores its trajectory. */
  addLap(n: number, start: number, dur: number | null, pitOut: boolean) {
    if (!dur) return;
    const end = start + dur * 1000;
    this.lapStart.set(n, end);
    const cur = this.best.get(n);
    if (pitOut || (cur && cur.dur <= dur)) return;
    const pts = (this.buf.get(n) ?? []).filter((p) => p.t >= start && p.t <= end).map((p) => ({ t: (p.t - start) / 1000, x: p.x, y: p.y }));
    if (pts.length > 50) this.best.set(n, { dur, pts });
  }

  /** Ghost = best lap interpolated at the elapsed time (of the latest sample, or of `sample`: the UI wants one ghost point per car sample); delta = elapsed minus the best lap's time at the point nearest to the car. */
  position(n: number, sample?: P) {
    const best = this.best.get(n),
      ls = this.lapStart.get(n),
      last = sample ?? this.buf.get(n)?.at(-1);
    if (!best || ls == null || !last) return null;
    const el = (last.t - ls) / 1000;
    if (el < 0 || el > best.dur * 1.3) return null; // slow lap (pit, safety car): no ghost
    const pts = best.pts;
    let k = pts.findIndex((p) => p.t >= el);
    if (k <= 0) k = k === 0 ? 1 : pts.length - 1;
    const a = pts[k - 1],
      b = pts[k],
      u = Math.min(1, Math.max(0, (el - a.t) / (b.t - a.t || 1)));
    let near = pts[0],
      nd = Infinity;
    for (const p of pts) {
      const d = (p.x - last.x) ** 2 + (p.y - last.y) ** 2;
      if (d < nd) {
        nd = d;
        near = p;
      }
    }
    const delta = el - near.t;
    if (Math.abs(delta) > 6) return null; // not comparable (pit exit, traffic, flags)
    return { driver_number: n, t: last.t, x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u, delta: +delta.toFixed(2) };
  }

  drivers() {
    return [...this.best.keys()];
  }
}
