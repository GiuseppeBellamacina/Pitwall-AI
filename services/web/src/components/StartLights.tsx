// Five red lights, used on the grid screens and as a small spinner.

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
