import { Component, type ReactNode, useEffect, useState } from "react";

/** Start lights as loading indicator: on one by one, then lights out, looping (steady with reduced motion). */
export function StartLights({ small = false }: { small?: boolean }) {
  return (
    <div className={`lights ${small ? "small" : ""}`} role="presentation">
      {[0, 1, 2, 3, 4].map((i) => (
        <i key={i} style={{ animationDelay: `${i * 0.45}s` }} />
      ))}
    </div>
  );
}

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

/** Seconds left until `at` (epoch ms), ticking every second; null without a deadline. */
export function useCountdown(at: number | null) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (at == null) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [at]);
  return at == null ? null : Math.max(0, Math.ceil((at - now) / 1000));
}

/** true if the browser can create a WebGL context (otherwise the 3D view is not offered). */
export function hasWebGL() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}

type BoundaryProps = { fallback: (error: Error, reset: () => void) => ReactNode; children: ReactNode };

/** Shows `fallback` instead of a blank page when its subtree throws while rendering. */
export class ErrorBoundary extends Component<BoundaryProps, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error("PitWall UI error:", error);
  }

  render() {
    const { error } = this.state;
    return error ? this.props.fallback(error, () => this.setState({ error: null })) : this.props.children;
  }
}
