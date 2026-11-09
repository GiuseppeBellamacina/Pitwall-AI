import { useState } from "react";

type Msg = { who: "me" | "ai"; text: string; source?: string };
const SUGGEST = ["Chi rischia l'undercut?", "Come sono le gomme di Leclerc?", "Confronta NOR e PIA"];

/** Race engineer chat: POST /api/ask -> Kafka f1.questions -> tool-using agent -> f1.answers. */
export default function Chat() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    const history = msgs.filter((m) => m.source !== "error").map((m) => ({ role: m.who === "me" ? "user" : "assistant", content: m.text }));
    setMsgs((m) => [...m, { who: "me", text: question }]);
    setQ("");
    setBusy(true);
    try {
      const r = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history }),
      }).then((r) => r.json());
      setMsgs((m) => [...m, { who: "ai", text: r.answer ?? r.error, source: r.source }]);
    } catch {
      setMsgs((m) => [...m, { who: "ai", text: "Gateway non raggiungibile.", source: "error" }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card chat">
      <h2>Radio box</h2>
      <div className="msgs">
        {!msgs.length && (
          <div className="suggest">
            {SUGGEST.map((s) => (
              <button type="button" key={s} onClick={() => ask(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.who}`}>
            {m.text}
            {m.source && m.source !== "llm" && <span className="badge">{m.source === "template" ? "auto" : m.source}</span>}
          </div>
        ))}
        {busy && <div className="msg ai wait">Il box sta guardando i dati…</div>}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <input
          value={q}
          maxLength={500} /* the gateway refuses longer questions */
          onChange={(e) => setQ(e.target.value)}
          placeholder="Chiedi al race engineer…"
          aria-label="Domanda al race engineer"
        />
        <button type="button" disabled={busy}>
          Invia
        </button>
      </form>
    </article>
  );
}
