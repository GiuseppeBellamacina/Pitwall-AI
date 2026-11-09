import { EngineModel } from "../public/engine-worklet.js";
const SR = 48000;
function stats(rpm: number, load: number, tone = 0.5, pitch = 0.7) {
  const m = new EngineModel(SR, 3);
  const out = new Float32Array(SR * 2);
  m.render(out, rpm, load, tone, pitch);
  const x = out.slice(SR / 2);
  // power spectrum by Goertzel on a log grid 40 Hz..8 kHz
  const freqs: number[] = [];
  for (let f = 40; f < 8000; f *= 1.04) freqs.push(f);
  const pw = freqs.map((hz) => { const w = (2 * Math.PI * hz) / SR; let re = 0, im = 0; for (let i = 0; i < x.length; i += 2) { re += x[i] * Math.cos(w * i); im += x[i] * Math.sin(w * i); } return re * re + im * im; });
  const tot = pw.reduce((a, b) => a + b, 0);
  const centroid = freqs.reduce((s, f, i) => s + f * pw[i], 0) / tot;
  const below500 = freqs.reduce((s, f, i) => s + (f < 500 ? pw[i] : 0), 0) / tot;
  const above2k = freqs.reduce((s, f, i) => s + (f > 2000 ? pw[i] : 0), 0) / tot;
  const peak = freqs[pw.indexOf(Math.max(...pw))];
  return `rpm ${rpm} load ${load} tone ${tone} pitch ${pitch}: centroid ${Math.round(centroid)} Hz, below 500 Hz ${(below500 * 100).toFixed(0)}%, above 2 kHz ${(above2k * 100).toFixed(0)}%, strongest ~${Math.round(peak)} Hz`;
}
for (const [r, l] of [[5000, 0.8], [9000, 1], [12000, 1], [9000, 0.1]] as [number, number][]) console.log(stats(r, l));
console.log("---");
for (const [t, p] of [[0.7, 0.7], [0.8, 0.75], [0.7, 0.8]] as [number, number][]) for (const [r, l] of [[6000, 0.8], [9000, 1], [12000, 1]] as [number, number][]) console.log(stats(r, l, t, p));
