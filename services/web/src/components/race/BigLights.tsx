// The start lights shown during the countdown.

export function BigLights({ lit, out }: { lit: number; out: boolean }) {
  return (
    <div className={`big-lights ${out ? "out" : ""}`} role="img" aria-label={out ? "Semaforo spento: via!" : `${lit} luci rosse accese`}>
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i}>
          <i className={!out && i < lit ? "on" : ""} />
          <i className={!out && i < lit ? "on" : ""} />
        </span>
      ))}
    </div>
  );
}
