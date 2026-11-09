import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import Chat from "./Chat";
import Hud from "./Hud";
import LapChart from "./LapChart";
import { useLive, useScene } from "./live";
import PitSim from "./PitSim";
import RaceScreens, { FLAG_MS, localStart, weatherText } from "./RaceScreens";
import { ErrorBoundary, FullScreen, hasWebGL, StartLights, useCountdown } from "./Screens";
import { battles, neutralization, redFlag } from "./strategy";
import Tower from "./Tower";
import type { CamMode, Quality } from "./Track3D";
import TrackMap from "./TrackMap";

const VOICE_RATE = 1.15; // commentary playback speed (1 = as synthesized)
const Track3D = lazy(() => import("./Track3D")); // three.js is loaded only when the 3D view is used
/** Light graphics by default on modest clients (few cores or little memory). */
const autoQuality = (): Quality =>
  (navigator.hardwareConcurrency ?? 8) <= 4 || ((navigator as { deviceMemory?: number }).deviceMemory ?? 8) <= 4 ? "low" : "high";
const CAMS: [CamMode, string][] = [
  ["auto", "Regia"],
  ["chase", "Inseguimento"],
  ["onboard", "Onboard"],
  ["heli", "Elicottero"],
];

// localStorage can throw (private mode): preferences are optional
const saved = (k: string, d: string) => {
  try {
    return localStorage.getItem(k) ?? d;
  } catch {
    return d;
  }
};
const save = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {}
};

export default function App() {
  const s = useLive();
  const life = s.lifecycle;
  const { scene, status: sceneStatus } = useScene(life.session);
  const flagLeft = useCountdown(life.phase === "finished" ? life.seenAt + FLAG_MS : null);
  const webgl = useMemo(hasWebGL, []);
  const retryIn = useCountdown(s.link.retryAt);
  const [selected, setSelected] = useState<number | null>(null);
  const [follow, setFollow] = useState(false);
  const [view, setView] = useState(webgl ? saved("view", "3d") : "2d");
  const pick = (v: string) => {
    setView(v);
    save("view", v);
  };
  const [quality, setQuality] = useState<Quality>(saved("quality", autoQuality()) as Quality);
  const pickQuality = (q: Quality) => {
    setQuality(q);
    save("quality", q);
  };
  const [voice, setVoice] = useState(false);
  const [cam, setCam] = useState<CamMode>(saved("cam", "auto") as CamMode);
  const [shot, setShot] = useState("");
  useEffect(() => {
    setSelected(null);
    setFollow(false);
  }, [life.session]); // the next race has other drivers: nothing stays selected
  const player = useRef<HTMLAudioElement | null>(null);
  const [spoken, setSpoken] = useState<string | null>(null);

  // one line queued while another is spoken (the commentator paces them); a newer one replaces it
  const queued = useRef<{ url: string; text: string } | null>(null);
  const busy = useRef(false); // an audio is being played (set from creation: play() resolves a moment later)
  const playNext = useRef<() => void>(() => {});
  playNext.current = () => {
    const n = queued.current;
    queued.current = null;
    busy.current = !!n;
    if (!n) return;
    const a = new Audio(n.url);
    player.current = a;
    a.playbackRate = VOICE_RATE; // the synthesized voice is a bit slow; pitch is preserved by default
    a.onplay = () => setSpoken(n.text);
    a.onended = a.onerror = () => {
      setSpoken((t) => (t === n.text ? null : t));
      playNext.current();
    };
    a.play().catch(() => {
      setSpoken(null);
      playNext.current();
    });
  };
  useEffect(() => {
    if (!voice || !s.audio) return;
    queued.current = { url: s.audio.url, text: s.audio.text };
    if (!busy.current) playNext.current();
  }, [s.audio, voice]);
  const toggleVoice = () => {
    if (voice) {
      queued.current = null;
      busy.current = false;
      player.current?.pause();
      setSpoken(null);
    }
    setVoice(!voice);
  };
  const caption = voice ? spoken : s.commentary.at(-1)?.text;

  // clicking the selected driver again frees the camera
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

  if (!s.link.everConnected) {
    if (s.link.failures < 3)
      return (
        <FullScreen kind="loading" title="Collegamento al pit wall">
          Mi collego al server che fa girare la gara.
        </FullScreen>
      );
    return (
      <FullScreen kind="error" title="Il server non risponde" action={{ label: "Riprova ora", onClick: s.retryNow }}>
        <p>La pagina è arrivata, ma il collegamento in tempo reale con il server non si apre.</p>
        <ul>
          <li>
            Sul server PitWall deve essere avviato con <code>start.ps1</code> (Windows) o <code>docker compose up -d</code> (Linux).
          </li>
          <li>Se ti colleghi da fuori, controlla che Tailscale sia attivo su entrambi i dispositivi.</li>
        </ul>
        <p className="screen-retry">{retryIn != null ? `Nuovo tentativo tra ${retryIn} s` : "Nuovo tentativo in corso…"}</p>
      </FullScreen>
    );
  }

  const lap = Math.max(0, ...Object.values(s.insights).map((i) => i.lap ?? 0));
  const noCars = Object.keys(s.locations).length === 0;
  const card = life.card;
  const raceLaps = card?.laps ?? scene?.circuit.raceLaps ?? 0;
  const podiumTime = life.phase === "finished" && !flagLeft; // the winner screen replaces the map
  const weather = s.weather ?? card?.weather ?? null;
  const neutral = neutralization(s.raceControl);
  const pitLoss = scene ? scene.circuit.pitLoss[neutral ?? "normal"] : 22;
  const rc = s.raceControl.at(-1);
  const duels = battles(s.insights);
  const focus = selected ?? Object.values(s.insights).find((i) => i.pos === 1)?.driver_number ?? null;

  return (
    <div className="app">
      {!s.connected && (
        <div className="banner" role="status">
          Connessione con il server persa: i dati sono fermi. {retryIn != null ? `Riprovo tra ${retryIn} s.` : "Riprovo…"}
          <button type="button" onClick={s.retryNow}>
            Riprova ora
          </button>
        </div>
      )}
      <header className="bar">
        <h1>PitWall</h1>
        <p className="race">
          {card?.meeting_name ?? scene?.circuit.name ?? "Gran Premio"}
          <span className="lap">
            Giro <b>{lap}</b>
            {raceLaps ? <>/{raceLaps}</> : null}
          </span>
        </p>
        {redFlag(s.raceControl) && <p className="flag red">Bandiera rossa: gara sospesa</p>}
        {neutral && <p className="flag sc">{neutral === "sc" ? "Safety car" : "Virtual safety car"}</p>}
        <p className="rc" title="Ultimo messaggio della direzione gara">
          {rc?.message}
        </p>
        {card && (
          <p className="where" title="Data e ora locali del via">
            {card.location}, {localStart(card)}
          </p>
        )}
        {weather && <p className="wx">{weatherText(weather)}</p>}
        <p className={`conn ${s.connected ? "on" : ""}`}>{s.connected ? "In diretta dal replay" : "Riconnessione…"}</p>
      </header>

      <Tower insights={s.insights} drivers={s.drivers} selected={selected} onSelect={choose} raceLaps={raceLaps || 60} pitLoss={pitLoss} />

      <section className="stage" aria-label="Mappa di gara">
        <div className="toolbar">
          <div className="seg" role="group" aria-label="Vista mappa">
            <button
              type="button"
              aria-pressed={view === "3d"}
              onClick={() => pick("3d")}
              disabled={!webgl}
              title={webgl ? undefined : "Il browser non supporta WebGL"}
            >
              3D
            </button>
            <button type="button" aria-pressed={view === "2d"} onClick={() => pick("2d")}>
              2D
            </button>
          </div>
          {view === "3d" && (
            <div className="seg" role="group" aria-label="Qualità grafica">
              <button
                type="button"
                aria-pressed={quality === "high"}
                onClick={() => pickQuality("high")}
                title="Ombre, satellite in alta risoluzione"
              >
                Alta
              </button>
              <button
                type="button"
                aria-pressed={quality === "low"}
                onClick={() => pickQuality("low")}
                title="Per PC poco potenti: niente ombre, meno alberi"
              >
                Leggera
              </button>
            </div>
          )}
          {view === "3d" && (
            <button type="button" className="cam" aria-pressed={follow} onClick={() => setFollow(!follow)}>
              {follow ? `Segui ${s.drivers[focus ?? -1]?.name_acronym ?? ""}` : "Camera libera"}
            </button>
          )}
          {view === "3d" && follow && (
            <div className="seg" role="group" aria-label="Inquadratura">
              {CAMS.map(([k, label]) => (
                <button
                  type="button"
                  key={k}
                  aria-pressed={cam === k}
                  onClick={() => {
                    setCam(k);
                    save("cam", k);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
          )}
        </div>
        {podiumTime ? null : view === "3d" ? (
          <ErrorBoundary
            fallback={(_, reset) => (
              <div className="map empty stage-msg" role="alert">
                <p>
                  <b>La vista 3D si è interrotta.</b> Può succedere con schede video o driver datati.
                </p>
                <div className="stage-msg-actions">
                  <button
                    type="button"
                    onClick={() => {
                      reset();
                      pick("2d");
                    }}
                  >
                    Passa alla 2D
                  </button>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => {
                      pickQuality("low");
                      reset();
                    }}
                  >
                    Riprova in grafica leggera
                  </button>
                </div>
              </div>
            )}
          >
            <Suspense
              fallback={
                <div className="map empty stage-msg">
                  <StartLights small />
                  <p>Carico la vista 3D…</p>
                </div>
              }
            >
              <Track3D
                key={quality}
                quality={quality}
                session={life.session}
                scene={scene}
                track={s.track}
                locations={s.locations}
                drivers={s.drivers}
                insights={s.insights}
                selected={selected}
                follow={follow}
                onPick={choose}
                weather={s.weather}
                battles={duels}
                camMode={cam}
                onShot={setShot}
                ghost={selected != null ? (s.ghosts[selected] ?? null) : null}
              />
            </Suspense>
          </ErrorBoundary>
        ) : (
          <TrackMap outline={scene?.circuit.outline} track={s.track} locations={s.locations} drivers={s.drivers} selected={selected} />
        )}
        {follow && view === "3d" && shot && <p className="shot">{shot}</p>}
        <RaceScreens life={life} weather={weather} drivers={s.drivers} />
        {noCars && (life.phase === "idle" || life.phase === "racing") && (
          <div className="stage-wait" role="status">
            <StartLights small />
            <p>
              <b>{life.phase === "idle" ? "In attesa della prima gara" : "Le auto stanno arrivando"}</b>
            </p>
            <small>
              {life.phase === "idle" ? "Il replay sta preparando la playlist di gare." : "Le posizioni compaiono tra pochi secondi."}
            </small>
          </div>
        )}
        {view === "3d" && sceneStatus === "building" && (
          <p className="scene-note" role="status">
            Ricostruisco il circuito in 3D: la prima volta servono alcuni minuti. Intanto vedi la pista semplificata.
          </p>
        )}
        {view === "3d" && sceneStatus === "unavailable" && (
          <p className="scene-note">Dati geografici non disponibili per questo circuito: mappa 3D semplificata.</p>
        )}
        {caption && (
          <p className={`caption ${voice ? "speaking" : ""}`} key={caption}>
            <small>{voice ? "In onda" : "Telecronaca"}</small>
            {caption}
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
            <button type="button" className="voice" aria-pressed={voice} onClick={toggleVoice}>
              {voice ? "Voce attiva" : "Attiva la voce"}
            </button>
          </div>
          <div className="feed">
            {[...s.commentary].reverse().map((c, i) => (
              <p key={c.date + i} className={i === 0 ? "latest" : ""}>
                {c.text}
                {c.source !== "llm" && (
                  <span className="badge" title="Generata senza LLM">
                    auto
                  </span>
                )}
              </p>
            ))}
            {!s.commentary.length && <p className="empty">La telecronaca parte con il primo evento di gara.</p>}
          </div>
        </article>
        <article className="card driver-card">
          {selected != null ? (
            <LapChart session={life.session} driver={selected} info={s.drivers[selected]} insight={s.insights[selected]} />
          ) : (
            <p className="empty">Scegli un pilota in classifica per vedere passo, degrado e giri.</p>
          )}
        </article>
        <Chat />
      </section>
    </div>
  );
}
