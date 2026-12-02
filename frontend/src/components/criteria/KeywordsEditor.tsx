import type { KeywordCriterion } from "../../types";

interface Props {
  value: KeywordCriterion[];
  onChange: (v: KeywordCriterion[]) => void;
  errorFor?: (path: string) => string | undefined;
}

export default function KeywordsEditor({ value, onChange, errorFor }: Props) {
  const set = (i: number, p: Partial<KeywordCriterion>) =>
    onChange(value.map((k, j) => (j === i ? { ...k, ...p } : k)));
  return (
    <div>
      <p className="muted">
        Words to look for in the listing description, e.g. basement, fenced
        yard.
      </p>
      {value.map((k, i) => {
        const err = errorFor?.(`criteria.keywords.${i}`);
        return (
          <div key={i}>
            <div className="criterion-row">
              <input
                aria-label={`Keyword ${i + 1}`}
                value={k.keyword}
                onChange={(e) => set(i, { keyword: e.target.value })}
              />
              <select
                aria-label={`Keyword ${i + 1} mode`}
                value={k.mode}
                onChange={(e) =>
                  set(i, { mode: e.target.value as KeywordCriterion["mode"] })
                }
              >
                <option value="dealbreaker">Dealbreaker</option>
                <option value="preference">Preference</option>
              </select>
              {k.mode === "preference" && (
                <select
                  aria-label={`Keyword ${i + 1} importance`}
                  value={k.importance}
                  onChange={(e) =>
                    set(i, { importance: Number(e.target.value) })
                  }
                >
                  {[1, 2, 3, 4, 5].map((n) => (
                    <option key={n} value={n}>
                      Importance {n}
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                className="btn btn-danger"
                aria-label={`Remove keyword ${i + 1}`}
                onClick={() => onChange(value.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
            {err && <div className="error field-error">{err}</div>}
          </div>
        );
      })}
      <button
        type="button"
        className="btn"
        onClick={() =>
          onChange([
            ...value,
            { keyword: "", mode: "preference", importance: 3 },
          ])
        }
      >
        Add keyword
      </button>
    </div>
  );
}
