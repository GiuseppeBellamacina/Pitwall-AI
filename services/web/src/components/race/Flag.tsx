// Chequered flag after the finish.

export function Flag() {
  return (
    <div className="flag-wave" role="img" aria-label="Bandiera a scacchi">
      <span className="pole" />
      <div className="cloth">
        {Array.from({ length: 12 }, (_, c) => (
          <i key={c} style={{ animationDelay: `${-c * 0.09}s` }} className={c % 2 ? "odd" : ""} />
        ))}
      </div>
    </div>
  );
}
