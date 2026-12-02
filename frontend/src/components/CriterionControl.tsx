import type { Direction, Mode, NumericCriterion } from "../types";

interface Props {
  label: string;
  value: NumericCriterion;
  onChange: (v: NumericCriterion) => void;
  unit?: string;
  allowDirection?: boolean;
  error?: string;
}

function parseNum(s: string): number | null {
  if (s.trim() === "") return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

export default function CriterionControl({
  label,
  value,
  onChange,
  unit,
  allowDirection,
  error,
}: Props) {
  const set = (patch: Partial<NumericCriterion>) =>
    onChange({ ...value, ...patch });
  const num = (key: "ideal" | "still_ok", text: string) => (
    <label className="field">
      <span>{text}</span>
      <input
        type="number"
        aria-label={`${label} ${text}`}
        value={value[key] ?? ""}
        onChange={(e) => set({ [key]: parseNum(e.target.value) })}
      />
      {unit && <span className="muted">{unit}</span>}
    </label>
  );

  return (
    <div className="criterion">
      <div className="criterion-row">
        <strong className="criterion-label">{label}</strong>
        <select
          aria-label={`${label} mode`}
          value={value.mode}
          onChange={(e) => set({ mode: e.target.value as Mode })}
        >
          <option value="ignore">Ignore</option>
          <option value="dealbreaker">Dealbreaker</option>
          <option value="preference">Preference</option>
        </select>
        {allowDirection && (
          <select
            aria-label={`${label} direction`}
            value={value.direction}
            onChange={(e) => set({ direction: e.target.value as Direction })}
          >
            <option value="lower">Fewer is better</option>
            <option value="higher">More is better</option>
          </select>
        )}
        {value.mode === "dealbreaker" && num("still_ok", "limit")}
        {value.mode === "preference" && (
          <>
            {num("ideal", "ideal")}
            {num("still_ok", "still OK")}
            <label className="field">
              <span>importance</span>
              <select
                aria-label={`${label} importance`}
                value={value.importance}
                onChange={(e) => set({ importance: Number(e.target.value) })}
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          </>
        )}
      </div>
      {error && <div className="error field-error">{error}</div>}
    </div>
  );
}
