import type { Driver, Insight } from "./live";
import { pitSim } from "./strategy";

type Props = {
  driver: number; insights: Record<number, Insight>; drivers: Record<number, Driver>;
  pitLoss: number; mode: "sc" | "vsc" | null;
};

/**
 * "Pit now?" panel: estimated rejoin position if the selected driver stopped this lap.
 * @param driver selected driver number
 * @param pitLoss current pit-lane time loss (s)
 * @param mode active neutralization, shown in the note
 */
export default function PitSim({ driver, insights, drivers, pitLoss, mode }: Props) {
  const s = pitSim(insights, driver, pitLoss);
  const name = (n?: number) => (n != null ? drivers[n]?.name_acronym ?? `#${n}` : "");
  if (!s) return null;
  return (
    <aside className="pitsim" aria-live="polite">
      <h3>Se {name(driver)} si ferma ora</h3>
      <p className="pitsim-pos">
        rientra <b>P{s.pos}</b>
        <span className={s.lost > 0 ? "down" : "up"}>{s.lost > 0 ? `perde ${s.lost}` : "nessuna posizione persa"}</span>
      </p>
      <p className="pitsim-gaps">
        {s.ahead != null && <>{s.gapAhead}s dietro a {name(s.ahead)}<br /></>}
        {s.behind != null && <>{s.gapBehind}s davanti a {name(s.behind)}</>}
      </p>
      <p className="pitsim-note">
        Tempo perso in pit lane {pitLoss.toFixed(1)}s{mode ? ` con ${mode === "sc" ? "safety car" : "virtual safety car"}` : ""}
      </p>
    </aside>
  );
}
