import { beforeEach, expect, test } from "bun:test";
import { apply } from "../src/state/apply";
import { lifecycle } from "../src/state/lifecycle";
import { isStale, locations, recent, remember, S, snapshot, startedAt, viewOf, views } from "../src/state/store";

beforeEach(() => {
  views.clear();
  startedAt.clear();
  locations.clear();
  recent.length = 0;
  S.life = { session: null, phase: "idle" };
});

test("session_start resets the view and re-applies low-rate data that arrived just before it", () => {
  lifecycle({ type: "session_start", session_key: 1, card: { circuit: "Monza" } }, 1000);
  viewOf(1).drivers[44] = { driver_number: 44, old: true };
  const early = { session_key: 1, driver_number: 16, name_acronym: "LEC" };
  remember("f1.drivers", early, 2000);
  lifecycle({ type: "session_start", session_key: 1, card: {} }, 1500); // the same race again, announced before `early`'s timestamp
  expect(viewOf(1).drivers[44]).toBeUndefined(); // clean view
  expect(viewOf(1).drivers[16]).toEqual(early); // replayed
  expect(S.life.phase).toBe("prestart");
});

test("messages older than the latest session_start are stale", () => {
  lifecycle({ type: "session_start", session_key: 7 }, 5000);
  expect(isStale(7, 4999)).toBe(true); // previous playlist loop
  expect(isStale(7, 5000)).toBe(false);
  expect(isStale(null, 6000)).toBe(true); // no session
  expect(isStale(8, 6000)).toBe(false); // a session never announced has no floor
});

test("lifecycle goes prestart -> racing -> finished with the next-race timer", () => {
  lifecycle({ type: "session_start", session_key: 1, start_in: 30 }, 1000);
  expect(S.life.startAt).toBe(31_000);
  lifecycle({ type: "race_start", session_key: 1 }, 40_000);
  expect(S.life.phase).toBe("racing");
  lifecycle({ type: "session_end", session_key: 1, classification: [], next_in: 45 }, 100_000);
  expect(S.life.phase).toBe("finished");
  expect(S.life.nextAt).toBe(145_000);
});

test("every position of the interval is kept per driver, only for the current session", () => {
  const loc = (n: number, x: number) => ({ driver_number: n, date: "2024-01-01T00:00:00Z", x, y: 0, z: 0 });
  apply("f1.location", loc(1, 1), viewOf(1), true);
  apply("f1.location", loc(1, 2), viewOf(1), true);
  apply("f1.location", loc(2, 9), viewOf(2), false);
  expect([...locations.values()].flat().map((l) => l.x)).toEqual([1, 2]); // driver 2 is not the current session
});

test("a car standing still for two minutes of race time is listed as retired in the snapshot, unless the race is suspended", () => {
  lifecycle({ type: "session_start", session_key: 1 }, 1000);
  const at = (sec: number, x = 100) => ({
    driver_number: 11,
    date: new Date(Date.UTC(2024, 4, 26, 13, 0, sec)).toISOString(),
    x,
    y: 0,
    z: 0,
  });
  const view = viewOf(1);
  for (const sec of [0, 60, 119]) apply("f1.location", at(sec), view, true);
  expect(snapshot().retired).toEqual([]);
  apply("f1.location", at(125), view, true);
  expect(snapshot().retired).toEqual([11]);
  expect("still" in snapshot()).toBe(false); // internal bookkeeping stays on the server
  apply("f1.location", at(130, 900), view, true); // drives off
  expect(snapshot().retired).toEqual([]);
  view.raceControl.push({ message: "RED FLAG" });
  for (const sec of [200, 400, 600]) apply("f1.location", at(sec, 900), view, true);
  expect(snapshot().retired).toEqual([]); // red flag: everybody waits
});

test("the replay speed follows the replayer: announced at session_start, changed by a speed event", () => {
  lifecycle({ type: "session_start", session_key: 3, speed: 5 }, 9000);
  expect(S.life.speed).toBe(5);
  expect(lifecycle({ type: "speed", session_key: 3, speed: 2 }, 9100)).toBe(true);
  expect(S.life.speed).toBe(2);
  lifecycle({ type: "race_start", session_key: 3 }, 9200);
  expect(S.life.speed).toBe(2); // the phases keep it
});
