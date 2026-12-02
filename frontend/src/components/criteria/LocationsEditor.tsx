interface Props {
  value: string[];
  onChange: (v: string[]) => void;
  error?: string;
}

export default function LocationsEditor({ value, onChange, error }: Props) {
  const set = (i: number, v: string) =>
    onChange(value.map((x, j) => (j === i ? v : x)));
  return (
    <div>
      <p className="muted">
        One city or ZIP per row, e.g. Boise, ID or 83702. Use Add location for more.
      </p>
      {value.map((loc, i) => (
        <div className="criterion-row" key={i}>
          <input
            aria-label={`Location ${i + 1}`}
            value={loc}
            placeholder="City, ST or ZIP"
            onChange={(e) => set(i, e.target.value)}
          />
          <button
            type="button"
            className="btn btn-danger"
            aria-label={`Remove location ${i + 1}`}
            disabled={value.length === 1 && loc === ""}
            onClick={() =>
              onChange(value.length === 1 ? [""] : value.filter((_, j) => j !== i))
            }
          >
            Remove
          </button>
        </div>
      ))}
      <button type="button" className="btn" onClick={() => onChange([...value, ""])}>
        Add location
      </button>
      {error && <div className="error field-error">{error}</div>}
    </div>
  );
}
