import { useEffect, useRef } from "react";
import { formatCommute, formatMoney } from "../format";
import type { ListingOut, SettableStatus, TagOut } from "../types";
import ScoreBadge from "./ScoreBadge";
import ScoreBreakdown from "./ScoreBreakdown";

export function tagText(tag: TagOut): string {
  const amt = tag.amount === null ? "" : ` ${formatMoney(tag.amount)}`;
  switch (tag.kind) {
    case "new":
      return "NEW";
    case "price_drop":
      return `PRICE ↓${amt}`;
    case "resurfaced":
      return `PRICE ↓${amt} since you ruled it out`;
    case "off_market":
      return "OFF MARKET";
  }
}

interface Props {
  listing: ListingOut;
  selected: boolean;
  onSelect: () => void;
  // May return the mutation's promise; failures are shown by the page.
  onStatus: (status: SettableStatus) => unknown;
}

export default function ListingCard({ listing: l, selected, onSelect, onStatus }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const sentSeen = useRef(false);

  function fire(status: SettableStatus, onError?: () => void) {
    Promise.resolve(onStatus(status)).catch(() => onError?.());
  }

  useEffect(() => {
    if (!selected) return;
    ref.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    if (l.status === "new" && !sentSeen.current) {
      sentSeen.current = true;
      // Allow a retry on the next open if the post fails.
      fire("seen", () => (sentSeen.current = false));
    }
    // onStatus identity may change every render; only selection/status matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, l.status]);

  const facts = [
    l.beds !== null ? `${l.beds}bd` : null,
    l.baths !== null ? `${l.baths}ba` : null,
    l.home_type,
    l.sqft !== null ? `${l.sqft.toLocaleString("en-US")} sqft` : null,
  ].filter(Boolean);
  const ruledOut = l.status === "ruled_out";
  const favorited = l.status === "favorited";

  return (
    <div
      ref={ref}
      className={`listing-card${selected ? " selected" : ""}`}
      onClick={onSelect}
    >
      {l.photo_url ? (
        <img className="photo" src={l.photo_url} alt="" loading="lazy" />
      ) : (
        <div className="photo photo-placeholder" data-testid="photo-placeholder" />
      )}
      <div className="card-body">
        <div className="card-title">
          <ScoreBadge score={l.score} /> <b>{l.address}</b>
          {l.tags.map((t) => (
            <span key={t.kind} className={`tag tag-${t.kind}`}>
              {tagText(t)}
            </span>
          ))}
        </div>
        <div>
          {l.price !== null ? formatMoney(l.price) : "Price n/a"}
          {l.payment && ` · ~${formatMoney(l.payment.total)}/mo est.`}
        </div>
        {facts.length > 0 && <div className="muted">{facts.join(" · ")}</div>}
        {l.commutes.map((c) => (
          <div key={c.label} className="muted">
            {c.label} {formatCommute(c)}
          </div>
        ))}
        {selected && (
          <>
            <ScoreBreakdown items={l.breakdown} />
            {l.notes.map((n) => (
              // Notes arrive with their own "⚠ " prefix.
              <div key={n} className="warn">
                {n}
              </div>
            ))}
            <div className="actions" onClick={(e) => e.stopPropagation()}>
              <button
                className="btn"
                onClick={() => fire(favorited ? "seen" : "favorited")}
              >
                {favorited ? "★ Unfavorite" : "★ Favorite"}
              </button>
              <button
                className="btn"
                onClick={() => fire(ruledOut ? "seen" : "ruled_out")}
              >
                {ruledOut ? "↺ Restore" : "✕ Rule out"}
              </button>
              {l.url && (
                <a className="btn" href={l.url} target="_blank" rel="noopener noreferrer">
                  View on Realtor.com ↗
                </a>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
