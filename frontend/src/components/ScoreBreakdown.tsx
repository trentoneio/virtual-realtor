import type { BreakdownOut } from "../types";

function formatValue(v: BreakdownOut["value"]): string {
  if (v === null) return "—";
  return typeof v === "number" ? v.toLocaleString("en-US") : v;
}

function Dots({ weight }: { weight: number }) {
  return (
    <span className="dots" aria-label={`importance ${weight}`}>
      {Array.from({ length: weight }, (_, i) => (
        <i key={i} />
      ))}
    </span>
  );
}

function Row({ item }: { item: BreakdownOut }) {
  if (item.mode === "bonus") {
    // The price edge: a few bonus points, not a weighted criterion.
    const points = typeof item.value === "number" ? item.value : 0;
    return (
      <div className="bk-row bk-bonus">
        <span>{item.label}</span>
        <span className="bk-mid">
          <span className="bk-text muted">
            +{points.toFixed(1)} bonus for a lower price
          </span>
        </span>
        <span className="bk-val" />
      </div>
    );
  }
  let body;
  if (item.mode === "dealbreaker") {
    const text = item.ignored
      ? "⚠ couldn't verify"
      : item.failed
        ? "Dealbreaker ✗ fails"
        : "Dealbreaker ✓";
    body = <span className="bk-text">{text}</span>;
  } else if (item.ignored) {
    body = <span className="bk-text muted">ignored (not listed)</span>;
  } else {
    // The API sends sub-scores as 0–1.
    const pct = Math.max(0, Math.min(100, (item.sub_score ?? 0) * 100));
    body = (
      <>
        <span className="bar" role="presentation">
          <i style={{ width: `${pct}%` }} />
        </span>
        <Dots weight={item.weight} />
      </>
    );
  }
  return (
    <div className="bk-row">
      <span>{item.label}</span>
      <span className="bk-mid">{body}</span>
      <span className="bk-val">{item.ignored ? "" : formatValue(item.value)}</span>
    </div>
  );
}

export default function ScoreBreakdown({ items }: { items: BreakdownOut[] }) {
  if (items.length === 0) return null;
  return (
    <div className="breakdown">
      {items.map((it) => (
        <Row key={it.key} item={it} />
      ))}
    </div>
  );
}
