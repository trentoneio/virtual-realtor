import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { Commute, NumericCriterion, TravelMode } from "../types";
import CriterionControl from "./CriterionControl";

interface Props {
  value: Commute[];
  onChange: (v: Commute[]) => void;
  onValidityChange: (valid: boolean) => void;
  /** Server error message for a path such as "criteria.commutes.0". */
  errorFor?: (path: string) => string | undefined;
}

const BLANK_CRITERION: NumericCriterion = {
  mode: "ignore",
  importance: 3,
  ideal: null,
  still_ok: null,
  direction: "lower",
};

interface Match {
  label: string | null; // matched place name, null while unmatched
  error: string | null;
  busy: boolean;
}

export default function CommuteEditor({
  value,
  onChange,
  onValidityChange,
  errorFor,
}: Props) {
  // Parallel to `value`. Commutes that arrive already saved count as matched.
  const [matches, setMatches] = useState<Match[]>(() =>
    value.map((c) => ({ label: c.address, error: null, busy: false })),
  );

  const valueRef = useRef(value);
  valueRef.current = value;
  const anyBusy = matches.some((m) => m.busy);

  const allMatched = value.every((_, i) => matches[i]?.label != null);
  useEffect(() => {
    onValidityChange(allMatched);
  }, [allMatched, onValidityChange]);

  const patch = (i: number, p: Partial<Commute>) =>
    onChange(value.map((c, j) => (j === i ? { ...c, ...p } : c)));
  const patchMatch = (i: number, p: Partial<Match>) =>
    setMatches((m) => m.map((x, j) => (j === i ? { ...x, ...p } : x)));

  function add() {
    onChange([
      ...value,
      {
        label: "",
        address: "",
        lat: 0,
        lon: 0,
        travel_mode: "drive",
        arrival_time: null,
        criterion: BLANK_CRITERION,
      },
    ]);
    setMatches((m) => [...m, { label: null, error: null, busy: false }]);
  }

  function remove(i: number) {
    onChange(value.filter((_, j) => j !== i));
    setMatches((m) => m.filter((_, j) => j !== i));
  }

  async function find(i: number) {
    const address = value[i].address;
    patchMatch(i, { busy: true, error: null });
    try {
      const r = await api.geocode(address);
      // Remove is locked while a lookup runs, so index i is still this row;
      // drop the result if its address changed in the meantime.
      if (valueRef.current[i]?.address !== address) {
        patchMatch(i, { busy: false });
        return;
      }
      onChange(
        valueRef.current.map((c, j) =>
          j === i ? { ...c, lat: r.lat, lon: r.lon } : c,
        ),
      );
      patchMatch(i, { label: r.label, busy: false });
    } catch (e) {
      patchMatch(i, {
        busy: false,
        error: e instanceof Error ? e.message : "Lookup failed.",
      });
    }
  }

  return (
    <div>
      {value.map((c, i) => {
        const n = i + 1;
        const m = matches[i] ?? { label: null, error: null, busy: false };
        const base = `criteria.commutes.${i}`;
        return (
          <div className="card" key={i}>
            <div className="criterion-row">
              <label className="field">
                <span>Label</span>
                <input
                  aria-label={`Commute ${n} label`}
                  value={c.label}
                  placeholder="Alex → office"
                  onChange={(e) => patch(i, { label: e.target.value })}
                />
              </label>
              <label className="field">
                <span>Address</span>
                <input
                  aria-label={`Commute ${n} address`}
                  value={c.address}
                  disabled={m.busy}
                  onChange={(e) => {
                    patch(i, { address: e.target.value });
                    patchMatch(i, { label: null, error: null });
                  }}
                />
              </label>
              <button
                type="button"
                className="btn"
                disabled={m.busy || c.address.trim() === ""}
                onClick={() => find(i)}
              >
                {m.busy ? "Finding…" : "Find"}
              </button>
              <button
                type="button"
                className="btn btn-danger"
                aria-label={`Remove commute ${n}`}
                disabled={anyBusy}
                onClick={() => remove(i)}
              >
                Remove
              </button>
            </div>
            {m.label != null && <div className="muted">Matched: {m.label}</div>}
            {m.label == null && !m.error && (
              <div className="muted">Find the address to use this commute.</div>
            )}
            {m.error && <div className="error field-error">{m.error}</div>}
            <div className="criterion-row">
              <label className="field">
                <span>Travel mode</span>
                <select
                  aria-label={`Commute ${n} travel mode`}
                  value={c.travel_mode}
                  onChange={(e) =>
                    patch(i, { travel_mode: e.target.value as TravelMode })
                  }
                >
                  <option value="drive">Drive</option>
                  <option value="cycle">Cycle</option>
                  <option value="walk">Walk</option>
                </select>
              </label>
              <label className="field">
                <span>Arrival time (optional)</span>
                <input
                  type="time"
                  aria-label={`Commute ${n} arrival time`}
                  value={c.arrival_time?.slice(0, 5) ?? ""}
                  onChange={(e) =>
                    patch(i, { arrival_time: e.target.value || null })
                  }
                />
              </label>
            </div>
            <div className="muted">
              Arrival time is used by future traffic-aware providers.
            </div>
            <CriterionControl
              label={`Commute ${n} minutes`}
              unit="min"
              value={c.criterion}
              onChange={(criterion) => patch(i, { criterion })}
              error={errorFor?.(base)}
            />
          </div>
        );
      })}
      <button type="button" className="btn" onClick={add}>
        Add commute
      </button>
    </div>
  );
}
