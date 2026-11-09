// Full-window message (loading / error) shown before the first connection.

import type { ReactNode } from "react";
import { StartLights } from "./StartLights";

type Screen = {
  kind: "loading" | "error";
  title: string;
  children?: ReactNode;
  action?: { label: string; onClick: () => void };
};

/** Full-screen state for connecting, server unreachable and crash. */
export function FullScreen({ kind, title, children, action }: Screen) {
  return (
    <main className={`screen ${kind}`} role={kind === "error" ? "alert" : "status"} aria-live="polite">
      <p className="screen-logo">PitWall</p>
      {kind === "loading" ? <StartLights /> : <div className="screen-flag" aria-hidden />}
      <h1>{title}</h1>
      {children && <div className="screen-text">{children}</div>}
      {action && (
        <button type="button" className="screen-action" onClick={action.onClick}>
          {action.label}
        </button>
      )}
    </main>
  );
}
