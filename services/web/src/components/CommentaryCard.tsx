import type { Commentary } from "../types/race";

type Props = { commentary: Commentary[]; voice: boolean; onToggleVoice: () => void };

/** The commentary feed (newest first) and the switch of the voice. */
export default function CommentaryCard({ commentary, voice, onToggleVoice }: Props) {
  return (
    <article className="card commentary">
      <div className="card-head">
        <h2>Telecronaca</h2>
        <button type="button" className="voice" aria-pressed={voice} onClick={onToggleVoice}>
          {voice ? "Voce attiva" : "Attiva la voce"}
        </button>
      </div>
      <div className="feed">
        {[...commentary].reverse().map((c, i) => (
          <p key={c.date + i} className={i === 0 ? "latest" : ""}>
            {c.text}
            {c.source !== "llm" && (
              <span className="badge" title="Generata senza LLM">
                auto
              </span>
            )}
          </p>
        ))}
        {!commentary.length && <p className="empty">La telecronaca parte con il primo evento di gara.</p>}
      </div>
    </article>
  );
}
