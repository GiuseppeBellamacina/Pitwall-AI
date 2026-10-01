import { lazy, Suspense, useState } from "react";
import Chat from "./Chat";
import LapChart from "./LapChart";
import Leaderboard from "./Leaderboard";
import TrackMap from "./TrackMap";
import { useLive } from "./live";

const Track3D = lazy(() => import("./Track3D")); // three.js caricato solo se serve

const saved = (k: string, d: string) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };
const save = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch {} };

export default function App() {
  const s = useLive();
  const [selected, setSelected] = useState<number | null>(null);
  const [view, setView] = useState(saved("view", "3d"));
  const [follow, setFollow] = useState(false);
  const pick = (v: string) => { setView(v); save("view", v); };
  const lap = Math.max(0, ...Object.values(s.insights).map((i) => i.lap ?? 0));
  const rc = s.raceControl.at(-1);

  return (
    <div className="app">
      <header>
        <h1>PIT<span>WALL</span> AI</h1>
        <div className="lap">GIRO <b>{lap}</b></div>
        {s.weather && (
          <div className="dim">Aria {s.weather.air_temperature}° · Pista {s.weather.track_temperature}°{s.weather.rainfall ? " · PIOGGIA" : ""}</div>
        )}
        <div className="rc" title="Direzione gara">{rc?.message}</div>
        <div className={`live ${s.connected ? "on" : ""}`}>{s.connected ? "● LIVE" : "○ OFFLINE"}</div>
      </header>
      <main>
        <section className="left">
          <div className="panel mapbox">
            <div className="toolbar">
              <div className="seg" role="group" aria-label="Vista">
                <button className={view === "2d" ? "on" : ""} onClick={() => pick("2d")}>2D</button>
                <button className={view === "3d" ? "on" : ""} onClick={() => pick("3d")}>3D</button>
              </div>
              {view === "3d" && (
                <button className={`ghost ${follow ? "on" : ""}`} onClick={() => setFollow(!follow)} aria-pressed={follow}>
                  {follow ? "◉" : "○"} Segui {selected != null ? s.drivers[selected]?.name_acronym : "leader"}
                </button>
              )}
            </div>
            {view === "3d" ? (
              <Suspense fallback={<div className="map empty">Carico la vista 3D…</div>}>
                <Track3D track={s.track} locations={s.locations} drivers={s.drivers} insights={s.insights} selected={selected} follow={follow} />
              </Suspense>
            ) : (
              <TrackMap track={s.track} locations={s.locations} drivers={s.drivers} selected={selected} />
            )}
          </div>
          <div className="panel commentary">
            <h2>Telecronaca AI</h2>
            {[...s.commentary].reverse().map((c, i) => (
              <p key={c.date + i} className={i === 0 ? "latest" : ""}>
                {c.text}{c.source !== "llm" && <span className="tag">template</span>}
              </p>
            ))}
            {!s.commentary.length && <p className="dim">La telecronaca parte col primo evento di gara.</p>}
          </div>
        </section>
        <section className="right">
          <div className="panel"><Leaderboard insights={s.insights} drivers={s.drivers} selected={selected} onSelect={setSelected} /></div>
          {selected != null && <LapChart driver={selected} info={s.drivers[selected]} insight={s.insights[selected]} />}
          <Chat />
        </section>
      </main>
    </div>
  );
}
