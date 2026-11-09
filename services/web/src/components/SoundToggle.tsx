type Props = { on: boolean; onToggle: () => void };

/** Toolbar switch of the sound effects (engine, tyres, start lights...): browsers allow sound only after a click, so it starts off. */
export default function SoundToggle({ on, onToggle }: Props) {
  return (
    <button
      type="button"
      className="cam sound-toggle"
      aria-pressed={on}
      onClick={onToggle}
      title="Effetti sonori: motore, gomme e freni del pilota seguito, semaforo, bandiera a scacchi, rumore della pista con la camera libera"
    >
      <svg
        viewBox="0 0 24 20"
        width="20"
        height="17"
        aria-hidden="true"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M3 7.5h3.5L11 3.5v13L6.5 12.500H3z" fill="currentColor" />
        {on ? (
          <>
            <path d="M14.500 7a4 4 0 0 1 0 6" />
            <path d="M17 4.500a7.500 7.500 0 0 1 0 11" />
          </>
        ) : (
          <path d="m15 7.500 5 5m0-5-5 5" />
        )}
      </svg>
      Suoni
    </button>
  );
}
