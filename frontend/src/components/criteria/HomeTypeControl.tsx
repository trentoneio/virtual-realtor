import type { HomeTypeCriterion, Mode } from "../../types";

const TYPES: [string, string][] = [
  ["house", "House"],
  ["townhome", "Townhome"],
  ["condo", "Condo"],
  ["multi_family", "Multi-family"],
  ["mobile", "Mobile"],
  ["land", "Land"],
  ["other", "Other"],
];

interface Props {
  value: HomeTypeCriterion;
  onChange: (v: HomeTypeCriterion) => void;
  error?: string;
}

export default function HomeTypeControl({ value, onChange, error }: Props) {
  const toggle = (t: string) =>
    onChange({
      ...value,
      accepted: value.accepted.includes(t)
        ? value.accepted.filter((x) => x !== t)
        : [...value.accepted, t],
    });
  return (
    <div className="criterion">
      <div className="criterion-row">
        <strong className="criterion-label">Home type</strong>
        <select
          aria-label="Home type mode"
          value={value.mode}
          onChange={(e) => onChange({ ...value, mode: e.target.value as Mode })}
        >
          <option value="ignore">Ignore</option>
          <option value="dealbreaker">Dealbreaker</option>
          <option value="preference">Preference</option>
        </select>
        {value.mode === "preference" && (
          <label className="field">
            <span>importance</span>
            <select
              aria-label="Home type importance"
              value={value.importance}
              onChange={(e) =>
                onChange({ ...value, importance: Number(e.target.value) })
              }
            >
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {value.mode !== "ignore" && (
        <div className="criterion-row">
          {TYPES.map(([key, text]) => (
            <label className="field" key={key}>
              <input
                type="checkbox"
                checked={value.accepted.includes(key)}
                onChange={() => toggle(key)}
              />
              <span>{text}</span>
            </label>
          ))}
        </div>
      )}
      {error && <div className="error field-error">{error}</div>}
    </div>
  );
}
