import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  keys,
  useCheckNow,
  useListings,
  useMarkAllSeen,
  useSearch,
  useSetListingStatus,
} from "../api";
import ListingCard from "../components/ListingCard";
import MapView from "../components/MapView";
import { checkedLabel } from "../format";
import type { Tab } from "../types";

const TABS: { tab: Tab; label: string }[] = [
  { tab: "new", label: "New" },
  { tab: "all", label: "All matches" },
  { tab: "shortlist", label: "★ Shortlist" },
  { tab: "ruled_out", label: "Ruled out" },
];

const EMPTY: Record<Tab, string> = {
  new: "No new homes since your last visit",
  all: "No homes match yet — the first check may still be running",
  shortlist: "Your shortlist is empty",
  ruled_out: "Nothing ruled out",
};

export default function ResultsPage() {
  const id = Number(useParams().id);
  const [tab, setTab] = useState<Tab>("new");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const search = useSearch(id);
  const listings = useListings(id, tab);
  const setStatus = useSetListingStatus(id, tab);
  const markSeen = useMarkAllSeen(id);
  const checkNow = useCheckNow(id);

  // Reload the lists when a running check finishes.
  const qc = useQueryClient();
  const checkRunning = search.data?.check_running;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (checkRunning === undefined) return;
    if (wasRunning.current && !checkRunning) {
      qc.invalidateQueries({ queryKey: keys.listingsFor(id) });
    }
    wasRunning.current = checkRunning;
  }, [checkRunning, id, qc]);

  if (search.isPending) return <div className="page muted">Loading…</div>;
  if (search.error) return <div className="page error">{search.error.message}</div>;
  const s = search.data;
  const rows = listings.data?.listings ?? [];
  const counts = listings.data?.counts;
  const running = s.check_running || checkNow.isPending;
  const padded = rows.some((l) => l.commutes.some((c) => c.padded));

  return (
    <div className="results">
      <div className="results-head">
        <h1>{s.name}</h1>
        <div className="tabs" role="tablist">
          {TABS.map(({ tab: t, label }) => (
            <button
              key={t}
              role="tab"
              aria-selected={t === tab}
              className={t === tab ? "tab on" : "tab"}
              onClick={() => {
                setTab(t);
                setSelectedId(null);
              }}
            >
              {label}
              {counts ? ` (${counts[t]})` : ""}
            </button>
          ))}
        </div>
        <div className="results-status">
          <span className="muted">
            {checkedLabel(s.last_quick_at, s.last_sweep_at, s.next_check_at)}
          </span>
          <Link to={`/searches/${id}/edit`} className="btn">
            Edit criteria
          </Link>
          <button
            className="btn btn-primary"
            disabled={running}
            onClick={() => checkNow.mutate()}
          >
            {running ? "Checking…" : "Check now"}
          </button>
        </div>
      </div>

      {/* The backend message already starts with "Last check failed:". */}
      {s.last_error && <div className="warn">{s.last_error}</div>}
      {checkNow.error && <div className="error">{checkNow.error.message}</div>}
      {setStatus.error && <div className="error">{setStatus.error.message}</div>}

      <div className="results-body">
        <div className="map-pane">
          <MapView
            listings={rows}
            destinations={s.criteria.commutes}
            selectedId={selectedId}
            onSelect={setSelectedId}
          />
        </div>
        <div className="list-pane">
          {tab === "new" && rows.length > 0 && (
            <button
              className="btn"
              disabled={markSeen.isPending}
              onClick={() => markSeen.mutate()}
            >
              Mark all seen
            </button>
          )}
          {listings.isPending && <p className="muted">Loading…</p>}
          {listings.error && <p className="error">{listings.error.message}</p>}
          {listings.data && rows.length === 0 && (
            <p className="muted">{EMPTY[tab]}</p>
          )}
          {rows.map((l) => (
            <ListingCard
              key={l.listing_id}
              listing={l}
              selected={l.listing_id === selectedId}
              onSelect={() => setSelectedId(l.listing_id)}
              onStatus={(status) =>
                setStatus.mutateAsync({ listingId: l.listing_id, status })
              }
            />
          ))}
          {padded && (
            <p className="muted">* est., includes rush-hour padding</p>
          )}
        </div>
      </div>
    </div>
  );
}
