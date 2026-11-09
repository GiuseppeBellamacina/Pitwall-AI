// Smooth car motion. Positions arrive in batches (about 5 per second) stamped with the race time they were recorded at;
// drawing the latest one makes the cars jump. Instead the cars are drawn a fraction of a second in the past, by walking along
// the buffered samples and interpolating between the two that surround the drawing time (a playout buffer, as in video streaming).

export type Sample = { t: number; x: number; y: number };
export type Pose = { x: number; y: number; heading: number | null };

const DELAY_MS = 350; // real-time delay between the data and the screen: enough to always have a sample ahead
const KEEP_MS = 4000; // real-time worth of samples kept behind the drawing time
const MAX_GAP_MS = 5000; // race time: samples further apart than this are a gap in the data (red flag), not a movement
const MIN_STEP = 0.5;
const MOVED = 20; // F1 units (2 m): a car that has moved less than this is standing still
export const STOP_HIDE_MS = 120_000; // race time: standing still this long means a crash site or a retirement // F1 units: a smaller step does not say where the car is heading

export class Motion {
  private buf = new Map<number, Sample[]>();
  private latest = 0; // race time (ms) of the newest sample
  private speed = 1; // race ms per real ms: the replay speed, learned from the data
  private play = 0; // race time (ms) being drawn
  private mark = { wall: 0, latest: 0 }; // last point used to measure the speed
  private lastAdvance = 0;
  private still = new Map<number, Sample>(); // where each car was when it last moved
  /** True while the race is suspended (red flag): every car is waiting, nobody is out. */
  suspended = false;
  private started = false;

  reset() {
    this.buf.clear();
    this.still.clear();
    this.started = false;
    this.speed = 1;
  }

  /** A batch of positions (`date` is the race time of each) received at real time `now` (ms). */
  push(batch: { driver_number: number; date: string; x: number; y: number }[], now: number) {
    for (const r of batch) {
      const t = Date.parse(r.date);
      if (Number.isNaN(t)) continue;
      const b = this.buf.get(r.driver_number) ?? [];
      if (b.length && t <= b[b.length - 1].t) continue; // out of order or repeated
      b.push({ t, x: r.x, y: r.y });
      const ref = this.still.get(r.driver_number);
      if (this.suspended || !ref || Math.hypot(r.x - ref.x, r.y - ref.y) > MOVED) this.still.set(r.driver_number, b[b.length - 1]);
      this.buf.set(r.driver_number, b);
      this.latest = Math.max(this.latest, t);
    }
    if (!this.started) {
      this.started = true;
      this.mark = { wall: now, latest: this.latest };
      this.lastAdvance = now;
      this.play = this.latest - DELAY_MS * this.speed;
    } else if (now - this.mark.wall >= 600 && this.latest > this.mark.latest) {
      const measured = (this.latest - this.mark.latest) / (now - this.mark.wall);
      if (measured > 0.2 && measured < 60) this.speed = this.speed === 1 ? measured : 0.7 * this.speed + 0.3 * measured; // a jump in race time is not a speed
      this.mark = { wall: now, latest: this.latest };
    }
  }

  /** Moves the drawing time forward to real time `now` (ms), nudging its pace to keep the buffer at the right size. */
  advance(now: number) {
    if (!this.started) return;
    const dt = Math.min(now - this.lastAdvance, 250);
    this.lastAdvance = now;
    const lead = (this.latest - this.play) / this.speed; // real ms of data still ahead of what is drawn
    if (lead > 3000 || lead < -200) {
      this.play = this.latest - DELAY_MS * this.speed; // a gap in the data (red flag) or a restart: do not chase it
    } else {
      const m = 1 + Math.max(-0.25, Math.min(0.25, ((lead - DELAY_MS) / DELAY_MS) * 0.25));
      this.play += dt * this.speed * m;
    }
    const floor = this.play - KEEP_MS * this.speed;
    for (const b of this.buf.values()) while (b.length > 2 && b[1].t < floor) b.shift();
  }

  /** The server says these cars have been standing still for a long time (the page was just opened): do not make them wait again. */
  assumeStopped(drivers: number[]) {
    for (const n of drivers) {
      const last = this.buf.get(n)?.at(-1);
      if (last) this.still.set(n, { t: last.t - STOP_HIDE_MS - 1, x: last.x, y: last.y }); // moving again resets it
    }
  }

  /** Race time (ms) the car has been standing still, 0 while the race is suspended. */
  stoppedFor(driver: number): number {
    const b = this.buf.get(driver),
      ref = this.still.get(driver);
    return b?.length && ref ? b[b.length - 1].t - ref.t : 0;
  }

  /** Where the driver's car is at the drawing time, and which way it is heading (null while it is not moving). */
  at(driver: number): Pose | null {
    const b = this.buf.get(driver);
    if (!b?.length) return null;
    const t = this.play;
    if (t <= b[0].t) return { x: b[0].x, y: b[0].y, heading: null };
    const last = b[b.length - 1];
    if (t >= last.t) return { x: last.x, y: last.y, heading: null };
    let i = b.length - 2;
    while (b[i].t > t) i--;
    const a = b[i],
      c = b[i + 1];
    if (c.t - a.t > MAX_GAP_MS) return { x: t - a.t < 500 ? a.x : c.x, y: t - a.t < 500 ? a.y : c.y, heading: null }; // data gap: no car drives that way
    const k = (t - a.t) / (c.t - a.t);
    const dx = c.x - a.x,
      dy = c.y - a.y;
    return { x: a.x + dx * k, y: a.y + dy * k, heading: Math.hypot(dx, dy) < MIN_STEP ? null : Math.atan2(dx, -dy) };
  }
}

/** The motion buffers of the page, fed by the live connection and read by the 3D view: the cars and the best-lap ghosts. */
export const motion = new Motion();
export const ghostMotion = new Motion();

/** A car that has not moved for two minutes of race time is out of the race (crash site, retirement): it is not drawn any more. */
export const retired = (driver: number) => motion.stoppedFor(driver) > STOP_HIDE_MS;
