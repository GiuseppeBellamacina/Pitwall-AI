import { lazy, Suspense, useEffect, useRef, useState } from "react";
import Chat from "./Chat";
import Hud from "./Hud";
import LapChart from "./LapChart";
import PitSim from "./PitSim";
import Tower from "./Tower";
import TrackMap from "./TrackMap";
import { useLive, useScene } from "./live";
import type { CamMode, Quality } from "./Track3D";
import { battles, neutralization } from "./strategy";

const Track3D = lazy(() => import("./Track3D")); // three.js is loaded only when the 3D view is used
/** Light graphics by default on modest clients (few cores or little memory): all heavy work stays on the server. */
const autoQuality = (): Quality =>
  (navigator.hardwareConcurrency ?? 8) <= 4 || ((navigator as { deviceMemory?: number }).deviceMemory ?? 8) <= 4 ? "low" : "high";
const CAMS: [CamMode, string][] = [["auto", "Regia"], ["chase", "Inseguimento"], ["onboard", "Onboard"], ["heli", "Elicottero"]];

/** Reads a persisted UI preference, falling back to `d` when storage is unavailable. */
const saved = (k: string, d: string) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };
/** Persists a UI preference, ignoring storage errors. */
const save = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch {} };

/**
 * Root layout: header, timing tower, 2D/3D race stage with HUD and pit simulator,
 * commentary feed, lap chart and race engineer chat.
 */
export default function App() {
  const s = useLive();
  const scene = useScene();
  const [selected, setSelected] = useState<number | null>(null);
  const [follow, setFollow] = useState(false);
  const [view, setView] = useState(saved("view", "3d"));
  const pick = (v: string) => { setView(v); save("view", v); };
  const [quality, setQuality] = useState<Quality>(saved("quality", autoQuality()) as Quality);
  const pickQuality = (q: Quality) => { setQuality(q); save("quality", q); };
  const [voice, setVoice] = useState(false);
  const [cam, setCam] = useState<CamMode>(saved("cam", "auto") as CamMode);
  const [shot, setShot] = useState("");
  const player = useRef<HTMLAudioElement | null>(null);
  const [spoken, setSpoken] = useState<string | null>(null);

  // Latest-only playback: a new line interrupts the previous one, and the caption shows what is
  // being heard so voice and text stay in sync.
  useEffect(() => {
    if (!voice || !s.audio) return;
    player.current?.pause();
    const a = (player.current = new Audio(s.audio.url));
    const text = s.audio.text;
    a.onplay = () => setSpoken(text);
    a.onended = a.onerror = () => setSpoken((t) => (t === text ? null : t));
    a.play().catch(() => setSpoken(null));
  }, [s.audio, voice]);
  const toggleVoice = () => {
    if (voice) { player.current?.pause(); setSpoken(null); }
    setVoice(!voice);
  };
  const caption = voice ? spoken : s.commentary.at(-1)?.text;

  // Clicking a driver selects and follows them; clicking the same driver again frees the camera.
  const choose = (n: number | null) => {
    const again = n === null || n === selected;
    setSelected(again ? null : n);
    setFollow(!again);
  };
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setFollow(false);
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, []);

  const lap = Math.max(0, ...Object.values(s.insights).map((i) => i.lap ?? 0));
  const raceLaps = scene?.circuit.raceLaps ?? 0;
  const neutral = neutralization(s.raceControl);
  const pitLoss = scene ? scene.circuit.pitLoss[neutral ?? "normal"] : 22;
  const rc = s.raceControl.at(-1);
  const duels = battles(s.insights);
  const focus = selected ?? Object.values(s.insights).find((i) => i.pos === 1)?.driver_number ?? null;

  return (
    <div className="app">
      <header className="bar">
        <h1>PitWall</h1>
        <p className="race">
          {scene?.circuit.name ?? "Gran Premio"}
          <span className="lap">Giro <b>{lap}</b>{raceLaps ? <>/{raceLaps}</> : null}</span>
        </p>
        {neutral && <p className="flag sc">{neutral === "sc" ? "Safety car" : "Virtual safety car"}</p>}
        <p className="rc" title="Ultimo messaggio della direzione gara">{rc?.message}</p>
        {s.weather && <p className="wx">Aria {s.weather.air_temperature}°, pista {s.weather.track_temperature}°{s.weather.rainfall ? ", pioggia" : ""}</p>}
        <p className={`conn ${s.connected ? "on" : ""}`}>{s.connected ? "In diretta dal replay" : "Gateway non raggiungibile"}</p>
      </header>

      <Tower insights={s.insights} drivers={s.drivers} selected={selected} onSelect={choose} raceLaps={raceLaps || 55} pitLoss={pitLoss} />

      <section className="stage" aria-label="Mappa di gara">
        <div className="toolbar">
          <div className="seg" role="group" aria-label="Vista mappa">
            <button aria-pressed={view === "3d"} onClick={() => pick("3d")}>3D</button>
            <button aria-pressed={view === "2d"} onClick={() => pick("2d")}>2D</button>
          </div>
          {view === "3d" && (
            <div className="seg" role="group" aria-label="Qualità grafica">
              <button aria-pressed={quality === "high"} onClick={() => pickQuality("high")} title="Ombre, satellite in alta risoluzione">Alta</button>
              <button aria-pressed={quality === "low"} onClick={() => pickQuality("low")} title="Per PC poco potenti: niente ombre, meno alberi">Leggera</button>
            </div>
          )}
          {view === "3d" && (
            <button className="cam" aria-pressed={follow} onClick={() => setFollow(!follow)}>
              {follow ? `Segui ${s.drivers[focus ?? -1]?.name_acronym ?? ""}` : "Camera libera"}
            </button>
          )}
          {view === "3d" && follow && (
            <div className="seg" role="group" aria-label="Inquadratura">
              {CAMS.map(([k, label]) => (
                <button key={k} aria-pressed={cam === k} onClick={() => { setCam(k); save("cam", k); }}>{label}</button>
              ))}
            </div>
          )}
        </div>
        {view === "3d" ? (
          <Suspense fallback={<div className="map empty">Carico la vista 3D…</div>}>
            <Track3D key={quality} quality={quality} scene={scene} track={s.track} locations={s.locations} drivers={s.drivers} insights={s.insights}
              selected={selected} follow={follow} onPick={choose} weather={s.weather} battles={duels} camMode={cam} onShot={setShot}
              ghost={selected != null ? s.ghosts[selected] ?? null : null} />
          </Suspense>
        ) : (
          <TrackMap track={s.track} locations={s.locations} drivers={s.drivers} selected={selected} />
        )}
        {follow && view === "3d" && shot && <p className="shot">{shot}</p>}
        {caption && (
          <p className={`caption ${voice ? "speaking" : ""}`} key={caption}>
            <small>{voice ? "In onda" : "Telecronaca"}</small>{caption}
          </p>
        )}
        {follow && focus != null && view === "3d" && (
          <Hud t={s.telemetry[focus]} d={s.drivers[focus]} ins={s.insights[focus]} ghost={s.ghosts[focus]} />
        )}
        {selected != null && <PitSim driver={selected} insights={s.insights} drivers={s.drivers} pitLoss={pitLoss} mode={neutral} />}
        {scene?.geo && <p className="credits">{scene.geo.attribution}</p>}
      </section>


      <section className="deck">
        <article className="card commentary">
          <div className="card-head">
            <h2>Telecronaca</h2>
            <button className="voice" aria-pressed={voice} onClick={toggleVoice}>
              {voice ? "Voce attiva" : "Attiva la voce"}
            </button>
          </div>
          <div className="feed">
            {[...s.commentary].reverse().map((c, i) => (
              <p key={c.date + i} className={i === 0 ? "latest" : ""}>
                {c.text}{c.source !== "llm" && <span className="badge" title="Generata senza LLM">auto</span>}
              </p>
            ))}
            {!s.commentary.length && <p className="empty">La telecronaca parte con il primo evento di gara.</p>}
          </div>
        </article>
        <article className="card driver-card">
          {selected != null
            ? <LapChart driver={selected} info={s.drivers[selected]} insight={s.insights[selected]} />
            : <p className="empty">Scegli un pilota in classifica per vedere passo, degrado e giri.</p>}
        </article>
        <Chat />
      </section>
    </div>
  );
}
