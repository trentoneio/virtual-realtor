interface Props {
  label: string;
  value: number | null;
  onChange: (v: number | null) => void;
  unit?: string;
  min?: number;
  step?: number | string;
  error?: string;
}

export default function NumberField({
  label,
  value,
  onChange,
  unit,
  min,
  step,
  error,
}: Props) {
  return (
    <div>
      <label className="field">
        <span>{label}</span>
        <input
          type="number"
          aria-label={label}
          min={min}
          step={step}
          value={value ?? ""}
          onChange={(e) => {
            const t = e.target.value;
            const n = Number(t);
            onChange(t.trim() === "" || !Number.isFinite(n) ? null : n);
          }}
        />
        {unit && <span className="muted">{unit}</span>}
      </label>
      {error && <div className="error field-error">{error}</div>}
    </div>
  );
}
