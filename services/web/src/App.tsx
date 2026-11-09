import { useEffect, useMemo, useState } from "react";
import { audioScene } from "./audio/scene";
import { sound } from "./audio/sound";
import Chat from "./components/Chat";
import CommentaryCard from "./components/CommentaryCard";
import { FullScreen } from "./components/FullScreen";
import Header from "./components/Header";
import Hud from "./components/Hud";
import LapChart from "./components/LapChart";
import MapView from "./components/MapView";
import MiniMap from "./components/MiniMap";
import PitSim from "./components/PitSim";
import { FLAG_MS } from "./components/race/constants";
import RaceScreens from "./components/race/RaceScreens";
import { SceneNote, WaitingForCars } from "./components/StageNotices";
import Toolbar from "./components/Toolbar";
import Tower from "./components/Tower";
import { useCountdown } from "./hooks/useCountdown";
import { useLive } from "./hooks/useLive";
import { useRaceCues } from "./hooks/useRaceCues";
import { useScene } from "./hooks/useScene";
import { useVoice } from "./hooks/useVoice";
import { motion } from "./lib/motion";
import { save, saved } from "./lib/prefs";
import { findBattles, neutralization, redFlag } from "./lib/strategy";
import { hasWebGL } from "./lib/webgl";
import type { CamMode, Quality } from "./track3d/types";

/** Light graphics by default on modest clients (few cores or little memory). */
const autoQuality = (): Quality =>
  (navigator.hardwareConcurrency ?? 8) <= 4 || ((navigator as { deviceMemory?: number }).deviceMemory ?? 8) <= 4 ? "low" : "high";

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
  const [cam, setCam] = useState<CamMode>(saved("cam", "auto") as CamMode);
  const pickCam = (c: CamMode) => {
    setCam(c);
    save("cam", c);
  };
  const [ghost, setGhost] = useState(saved("ghost", "on") === "on");
  const pickGhost = (on: boolean) => {
    setGhost(on);
    save("ghost", on ? "on" : "off");
  };
  const [soundOn, setSoundOn] = useState(false);
  const toggleSound = async () => {
    // the browser lets the sound start only inside a click: this is the click
    if (soundOn) {
      sound.disable();
      setSoundOn(false);
      return;
    }
    try {
      await sound.enable();
      setSoundOn(true);
    } catch (e) {
      console.error("sound: the engine could not be loaded", e);
    }
  };
  audioScene.telemetry = s.telemetry; // the engine sounds follow the telemetry of the followed driver and of the cars nearby
  useRaceCues(life);
  const [shot, setShot] = useState("");
  motion.suspended = redFlag(s.raceControl); // under a red flag every car stands still: nobody is retired
  const { voice, spoken, toggleVoice } = useVoice(s.audio);
  useEffect(() => {
    setSelected(null);
    setFollow(false);
  }, [life.session]); // the next race has other drivers: nothing stays selected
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
  const duels = findBattles(s.insights);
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
      <Header
        title={card?.meeting_name ?? scene?.circuit.name ?? "Gran Premio"}
        lap={lap}
        raceLaps={raceLaps}
        card={card}
        raceControl={s.raceControl}
        weather={weather}
        connected={s.connected}
      />

      <Tower insights={s.insights} drivers={s.drivers} selected={selected} onSelect={choose} raceLaps={raceLaps || 60} pitLoss={pitLoss} />

      <section className="stage" aria-label="Mappa di gara">
        <Toolbar
          view={view}
          onView={pick}
          webgl={webgl}
          quality={quality}
          onQuality={pickQuality}
          follow={follow}
          onFollow={setFollow}
          followName={s.drivers[focus ?? -1]?.name_acronym ?? ""}
          cam={cam}
          onCam={pickCam}
          ghost={ghost}
          onGhost={pickGhost}
          sound={soundOn}
          onSound={toggleSound}
          speed={s.lifecycle.speed}
        />
        {podiumTime ? null : (
          <MapView
            live={s}
            view={view}
            onView={pick}
            quality={quality}
            onQuality={pickQuality}
            scene={scene}
            selected={selected}
            follow={follow}
            onPick={choose}
            battles={duels}
            cam={cam}
            ghost={ghost}
            onShot={setShot}
          />
        )}
        {view === "3d" && !podiumTime && (
          <MiniMap scene={scene} track={s.track} locations={s.locations} drivers={s.drivers} selected={selected} onPick={choose} />
        )}
        {follow && view === "3d" && shot && <p className="shot">{shot}</p>}
        <RaceScreens life={life} weather={weather} drivers={s.drivers} />
        {noCars && (life.phase === "idle" || life.phase === "racing") && <WaitingForCars phase={life.phase} />}
        {view === "3d" && <SceneNote status={sceneStatus} />}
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
        <CommentaryCard commentary={s.commentary} voice={voice} onToggleVoice={toggleVoice} />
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
