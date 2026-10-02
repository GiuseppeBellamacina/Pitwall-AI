import { expect, test } from "bun:test";
import { Ghosts } from "./ghost";

// pista rettilinea: x = 100 unità/s nel giro "best" (90 s)
const lap = (g: Ghosts, n: number, start: number, speed: number, until: number) => {
  for (let s = 0; s <= until; s += 0.27) g.addLocation(n, start + s * 1000, s * speed, 0);
};

test("salva il giro migliore e restituisce ghost e delta", () => {
  const g = new Ghosts();
  lap(g, 16, 0, 100, 90);
  g.addLap(16, 0, 90, false);           // best = 90 s
  expect(g.drivers()).toEqual([16]);
  lap(g, 16, 90_000, 90, 45);           // giro in corso più lento (90 unità/s), dopo 45 s
  const p = g.position(16)!;
  expect(p.x).toBeCloseTo(4500, -2);    // il ghost dopo 45 s è a x=4500
  expect(p.delta).toBeGreaterThan(4);   // l'auto è a x≈4050: il best ci passava a 40.5 s -> +4.5 s
});

test("niente best da giri di uscita box o più lenti", () => {
  const g = new Ghosts();
  lap(g, 1, 0, 100, 90);
  g.addLap(1, 0, 90, true);
  expect(g.drivers()).toEqual([]);
  g.addLap(1, 0, 90, false);
  lap(g, 1, 90_000, 100, 95);
  g.addLap(1, 90_000, 95, false);       // più lento: il best resta quello da 90
  lap(g, 1, 185_000, 100, 30);
  expect(g.position(1)!.delta).toBeCloseTo(0, 0); // stesso passo del best (90 s) -> delta ~0
});
