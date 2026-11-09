// Whole seconds left until an epoch-ms instant (null when there is none).

import { useEffect, useState } from "react";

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
