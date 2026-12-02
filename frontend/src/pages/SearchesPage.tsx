import { Link } from "react-router-dom";
import { useDeleteSearch, useSearches } from "../api";
import type { SearchOut } from "../types";

function lastChecked(s: SearchOut): string {
  const times = [s.last_quick_at, s.last_sweep_at].filter(
    (t): t is string => t !== null,
  );
  if (times.length === 0) return "Not checked yet";
  const latest = times.reduce((a, b) =>
    new Date(a).getTime() >= new Date(b).getTime() ? a : b,
  );
  return `Last checked ${new Date(latest).toLocaleString()}`;
}

export default function SearchesPage() {
  const searches = useSearches();
  const remove = useDeleteSearch();

  function onDelete(s: SearchOut) {
    if (window.confirm(`Delete "${s.name}" and all of its results?`)) {
      remove.mutate(s.id);
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Searches</h1>
        <Link to="/searches/new" className="btn btn-primary">
          New search
        </Link>
      </div>

      {remove.error && <p className="error">{remove.error.message}</p>}
      {searches.isPending && <p className="muted">Loading…</p>}
      {searches.error && <p className="error">{searches.error.message}</p>}
      {searches.data?.length === 0 && (
        <p className="muted">No searches yet. Create one to get started.</p>
      )}

      {searches.data?.map((s) => (
        <div className="card" key={s.id}>
          <div className="card-row">
            <div>
              <strong>{s.name}</strong>
              <div className="muted">
                {s.check_running ? "Checking now…" : lastChecked(s)}
              </div>
            </div>
            <div className="actions">
              <Link to={`/searches/${s.id}`} className="btn btn-primary">
                Results
              </Link>
              <Link to={`/searches/${s.id}/edit`} className="btn">
                Edit
              </Link>
              <button
                type="button"
                className="btn btn-danger"
                disabled={remove.isPending}
                onClick={() => onDelete(s)}
              >
                Delete
              </button>
            </div>
          </div>
          {s.last_error && <div className="warn">{s.last_error}</div>}
        </div>
      ))}
    </div>
  );
}
