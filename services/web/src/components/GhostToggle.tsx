type Props = { on: boolean; onToggle: () => void };

/** Toolbar switch of the best-lap ghost car: a Formula 1 car (open wheels, wings, halo) with a speed trail. */
export default function GhostToggle({ on, onToggle }: Props) {
  const label = on ? "Nascondi l'auto fantasma" : "Mostra l'auto fantasma";
  return (
    <button
      type="button"
      className="cam ghost-toggle"
      aria-pressed={on}
      title={`${label}: il miglior giro del pilota selezionato, per confrontare il ritmo`}
      onClick={onToggle}
    >
      <svg viewBox="0 0 40 24" width="34" height="20" aria-hidden="true">
        <g stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" fill="none">
          <path d="M1 9.5h6.5" opacity="0.35" />
          <path d="M0.5 13h8" opacity="0.6" />
          <path d="M3 16.5h5.5" opacity="0.35" />
        </g>
        <g fill="currentColor" stroke="currentColor">
          <path d="M9.5 7h5v1.6h-5zM9.5 5.8h1v5.7h-1z" stroke="none" />
          <path d="M12.6 8.6l2 4" strokeWidth="0.9" />
          <path d="M14 16l.5-3.2 4.5-.8 1.5-3.4h2.1l1 3 3.4-.2 2.6 1.3 7.4 2 .6 1.4z" stroke="none" />
          <path d="M24.8 11.2a1.9 2.3 0 0 1 3.8 0" fill="none" strokeWidth="0.9" />
          <path d="M34.5 18.4H40v1.5h-5.5zM38.2 16.1v2.3" strokeWidth="0.9" />
        </g>
        <g fill="currentColor" className="ghost-wheel">
          <circle cx="14.5" cy="16.8" r="3.6" />
          <circle cx="32.2" cy="17.4" r="3.1" />
        </g>
        <g className="ghost-hub">
          <circle cx="14.5" cy="16.8" r="1.2" />
          <circle cx="32.2" cy="17.4" r="1.2" />
        </g>
      </svg>
      Fantasma
    </button>
  );
}
