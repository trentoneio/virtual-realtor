import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  PAGE_SIZE,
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

// The API accepts at most this many kept ids; the oldest drop off.
const MAX_KEEP = 500;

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
  // A fresh page per search: tab, page, kept homes and selection reset.
  return <Results key={id} id={id} />;
}

function Results({ id }: { id: number }) {
  const [tab, setTab] = useState<Tab>("new");
  const [page, setPage] = useState(1);
  // Homes whose status changed on this tab: kept in place (see useListings).
  const [kept, setKept] = useState<number[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const search = useSearch(id);
  const listings = useListings(id, tab, page, kept);
  const setStatus = useSetListingStatus(id, tab, page);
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

  // The API clamps a page past the end (e.g. after a check shrank the
  // list) to the last page; follow it so the cache keys line up.
  // Only follow a settled answer, so a refetch in flight cannot bounce it.
  const servedPage = listings.isFetching ? undefined : listings.data?.page;
  useEffect(() => {
    if (servedPage !== undefined && servedPage !== page) setPage(servedPage);
  }, [servedPage, page]);

  // The tab's last known size, so the pager stays put while a page loads.
  const [known, setKnown] = useState<{ tab: Tab; total: number } | null>(null);
  const servedTotal = listings.data?.total;
  useEffect(() => {
    if (servedTotal !== undefined) setKnown({ tab, total: servedTotal });
  }, [servedTotal, tab]);

  if (search.isPending) return <div className="page muted">Loading…</div>;
  if (search.error) return <div className="page error">{search.error.message}</div>;
  const s = search.data;
  const rows = listings.data?.listings ?? [];
  const counts = listings.data?.counts;
  const running = s.check_running || checkNow.isPending;
  const padded = rows.some((l) => l.commutes.some((c) => c.padded));
  const total =
    listings.data?.total ?? (known?.tab === tab ? known.total : 0);
  const pageSize = listings.data?.page_size ?? PAGE_SIZE;
  const pages = Math.max(page, Math.ceil(total / pageSize));
  const goTo = (p: number) => {
    setPage(p);
    setSelectedId(null);
  };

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
                setPage(1);
                setKept([]);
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
      {s.last_warning && <p className="muted">⚠ {s.last_warning}</p>}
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
              onClick={() => {
                setKept([]);
                markSeen.mutate();
              }}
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
              onStatus={(status) => {
                setKept((k) =>
                  k.includes(l.listing_id)
                    ? k
                    : [...k, l.listing_id].slice(-MAX_KEEP),
                );
                return setStatus.mutateAsync({ listingId: l.listing_id, status });
              }}
            />
          ))}
          {pages > 1 && (
            <div className="pager">
              <button
                className="btn"
                disabled={page <= 1}
                onClick={() => goTo(page - 1)}
              >
                Prev
              </button>
              <span className="muted">{`Page ${page} of ${pages}`}</span>
              <button
                className="btn"
                disabled={page >= pages}
                onClick={() => goTo(page + 1)}
              >
                Next
              </button>
            </div>
          )}
          {padded && (
            <p className="muted">* est., includes rush-hour padding</p>
          )}
        </div>
      </div>
    </div>
  );
}
