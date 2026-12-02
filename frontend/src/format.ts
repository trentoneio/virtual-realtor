export type ScoreColor = "high" | "mid" | "low" | "none";

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

export function formatMoney(n: number): string {
  return money.format(n);
}

export interface CommuteLike {
  minutes: number | null;
  estimated: boolean;
  padded: boolean;
}

/** ORS times are always estimates (`~`); padded drive times also get `*`. */
export function formatCommute(c: CommuteLike): string {
  if (c.minutes === null) return "unavailable";
  return `~${Math.round(c.minutes)} min${c.padded ? "*" : ""}`;
}

/**
 * Score as shown on cards: whole numbers stay whole, otherwise one decimal
 * so the small price edge between otherwise equal homes stays visible.
 */
export function formatScore(score: number | null): string {
  if (score === null) return "—";
  const tenths = Math.round(score * 10) / 10;
  return Number.isInteger(tenths) ? String(tenths) : tenths.toFixed(1);
}

export function scoreColor(score: number | null): ScoreColor {
  if (score === null) return "none";
  if (score >= 80) return "high";
  if (score >= 60) return "mid";
  return "low";
}

function span(ms: number): string {
  const min = Math.round(ms / 60000);
  if (min < 1) return "<1 min";
  if (min < 60) return `${min} min`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h`;
  return `${Math.round(h / 24)} d`;
}

/** "Last checked 2 h ago · next in 4 h", or "Never checked". */
export function checkedLabel(
  lastQuick: string | null,
  lastSweep: string | null,
  nextCheck: string | null,
  now: number = Date.now(),
): string {
  const times = [lastQuick, lastSweep]
    .filter((t): t is string => t !== null)
    .map((t) => new Date(t).getTime());
  if (times.length === 0) return "Never checked";
  const last = `Last checked ${span(now - Math.max(...times))} ago`;
  if (!nextCheck) return last;
  const dt = new Date(nextCheck).getTime() - now;
  return `${last} · ${dt <= 0 ? "next check due" : `next in ${span(dt)}`}`;
}
