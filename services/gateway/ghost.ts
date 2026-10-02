type P = { t: number; x: number; y: number };

/**
 * Ghost lap tracker.
 *
 * Records each driver's best-lap trajectory and, during the current lap, reports where the
 * "ghost" would be plus a live delta (negative = faster than the best). Everything runs on event time.
 */
export class Ghosts {
  private buf = new Map<number, P[]>();                       // recent samples (t in ms)
  private best = new Map<number, { dur: number; pts: P[] }>(); // best lap (t in s from lap start)
  private lapStart = new Map<number, number>();               // start of the current lap (ms)

  /**
   * Buffers a location sample, keeping about 6 minutes of history.
   * @param n driver number
   * @param t event time in ms
   * @param x F1 x coordinate
   * @param y F1 y coordinate
   */
  addLocation(n: number, t: number, x: number, y: number) {
    const b = this.buf.get(n) ?? [];
    b.push({ t, x, y });
    while (b.length && b[0].t < t - 360_000) b.shift();
    this.buf.set(n, b);
  }

  /**
   * Registers a completed lap: the next one starts now; if it is a clean new best, stores its trajectory.
   * @param n driver number
   * @param start lap start in ms
   * @param dur lap duration in s (null = invalid lap, ignored)
   * @param pitOut true for pit-out laps, which never become the best
   */
  addLap(n: number, start: number, dur: number | null, pitOut: boolean) {
    if (!dur) return;
    const end = start + dur * 1000;
    this.lapStart.set(n, end);
    const cur = this.best.get(n);
    if (pitOut || (cur && cur.dur <= dur)) return;
    const pts = (this.buf.get(n) ?? []).filter((p) => p.t >= start && p.t <= end).map((p) => ({ t: (p.t - start) / 1000, x: p.x, y: p.y }));
    if (pts.length > 50) this.best.set(n, { dur, pts });
  }

  /**
   * Ghost position and live delta for a driver.
   *
   * The ghost is interpolated on the best lap at the current elapsed time; the delta compares
   * elapsed time with the best-lap time at the trajectory point nearest to the car.
   * @param n driver number
   * @returns ghost `{ driver_number, x, y, delta }`, or null when there is no comparable lap
   */
  position(n: number) {
    const best = this.best.get(n), ls = this.lapStart.get(n), last = this.buf.get(n)?.at(-1);
    if (!best || ls == null || !last) return null;
    const el = (last.t - ls) / 1000;
    if (el < 0 || el > best.dur * 1.3) return null; // slow lap (pit, safety car): no ghost
    const pts = best.pts;
    let k = pts.findIndex((p) => p.t >= el);
    if (k <= 0) k = k === 0 ? 1 : pts.length - 1;
    const a = pts[k - 1], b = pts[k], u = Math.min(1, Math.max(0, (el - a.t) / (b.t - a.t || 1)));
    let near = pts[0], nd = Infinity;
    for (const p of pts) { const d = (p.x - last.x) ** 2 + (p.y - last.y) ** 2; if (d < nd) { nd = d; near = p; } }
    const delta = el - near.t;
    if (Math.abs(delta) > 6) return null; // not comparable (pit exit, traffic, flags)
    return { driver_number: n, x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u, delta: +delta.toFixed(2) };
  }

  /** @returns the drivers that have a recorded best lap */
  drivers() { return [...this.best.keys()]; }
}
