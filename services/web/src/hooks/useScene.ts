// Loads the 3D scene of a race from the gateway.

import { useEffect, useState } from "react";
import type { Scene, SceneStatus } from "../types/scene";

/** Loads `/api/scene` per race; retries every 10 s while geo builds it (503), 404 = no scene, keep the simple map. */
export function useScene(session: number | null) {
  const [scene, setScene] = useState<Scene | null>(null);
  const [status, setStatus] = useState<SceneStatus>("loading");
  useEffect(() => {
    let stop = false,
      retry: ReturnType<typeof setTimeout> | undefined;
    setScene(null);
    setStatus("loading");
    const load = async () => {
      try {
        const r = await fetch(`/api/scene${session != null ? `?session=${session}` : ""}`);
        if (stop) return;
        if (r.ok) {
          setScene(await r.json());
          setStatus("ready");
          return;
        }
        if (r.status === 404) {
          setStatus("unavailable");
          return;
        }
        setStatus("building");
      } catch {
        /* gateway unreachable: the connection screens already say so */
      }
      if (!stop) retry = setTimeout(load, 10_000);
    };
    load();
    return () => {
      stop = true;
      clearTimeout(retry);
    };
  }, [session]);
  return { scene, status };
}
