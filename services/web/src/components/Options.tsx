import { type CSSProperties, type ReactNode, useEffect, useRef, useState } from "react";
import { setVolume, VOLUME_LABELS, type VolumeKey, volumes } from "../audio/settings";
import type { Quality } from "../track3d/types";

const KEYS = Object.keys(VOLUME_LABELS) as VolumeKey[];
const SPEEDS = [1, 2, 3, 4, 5];

type Props = {
  view: string;
  quality: Quality;
  onQuality: (q: Quality) => void;
  sound: boolean;
  onSound: () => void;
  speed?: number;
};

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="opt-section">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

// the sound switch only affects the effects: the general volume and the commentary voice stay adjustable
function Slider({ id, disabled }: { id: VolumeKey; disabled: boolean }) {
  const [, redraw] = useState(0);
  const pct = Math.round(volumes[id] * 100);
  return (
    <label className="opt-slider" aria-disabled={disabled}>
      <span>{VOLUME_LABELS[id]}</span>
      <output>{pct}</output>
      <input
        type="range"
        min={0}
        max={100}
        value={pct}
        disabled={disabled}
        style={{ "--fill": `${pct}%` } as CSSProperties}
        onChange={(e) => {
          setVolume(id, Number(e.target.value) / 100);
          redraw((n) => n + 1);
        }}
      />
    </label>
  );
}

/** One button in the toolbar that opens every setting: replay speed, graphics, sound switch and volumes (saved in the browser). */
export default function Options({ view, quality, onQuality, sound, onSound, speed }: Props) {
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState<number | null>(null); // speed shown at once, until the replayer confirms it
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => setAsked(null), [speed]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => !root.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const shown = asked ?? speed;
  const pickSpeed = (v: number) => {
    setAsked(v);
    fetch("/api/speed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value: v }) }).catch(() =>
      setAsked(null),
    );
  };
  return (
    <div className="options" ref={root}>
      <button
        type="button"
        className="cam options-btn"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
        title="Opzioni: velocità, grafica, suoni"
      >
        <svg
          viewBox="0 0 24 24"
          width="18"
          height="18"
          aria-hidden="true"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        >
          <path d="M4 7h10M18 7h2M4 17h2M10 17h10" />
          <circle cx="16" cy="7" r="2.2" />
          <circle cx="8" cy="17" r="2.2" />
        </svg>
        Opzioni
        {speed ? <span className="options-speed">x{speed}</span> : null}
      </button>
      {open && (
        <div className="options-panel" role="dialog" aria-label="Opzioni">
          <Section title="Velocità della simulazione">
            <div className="opt-seg" role="group" aria-label="Velocità">
              {SPEEDS.map((v) => (
                <button type="button" key={v} aria-pressed={shown === v} onClick={() => pickSpeed(v)}>
                  x{v}
                </button>
              ))}
            </div>
          </Section>
          {view === "3d" && (
            <Section title="Grafica">
              <div className="opt-seg" role="group" aria-label="Qualità grafica">
                <button
                  type="button"
                  aria-pressed={quality === "high"}
                  onClick={() => onQuality("high")}
                  title="Ombre, satellite in alta risoluzione"
                >
                  Alta
                </button>
                <button
                  type="button"
                  aria-pressed={quality === "low"}
                  onClick={() => onQuality("low")}
                  title="Per PC poco potenti: niente ombre, meno alberi"
                >
                  Leggera
                </button>
              </div>
            </Section>
          )}
          <Section title="Audio">
            <button type="button" className="opt-switch" role="switch" aria-checked={sound} onClick={onSound}>
              <span>Effetti sonori</span>
              <i aria-hidden="true" />
            </button>
            {KEYS.map((k) => (
              <Slider key={k} id={k} disabled={!sound && k !== "voice" && k !== "master"} />
            ))}
          </Section>
        </div>
      )}
    </div>
  );
}
