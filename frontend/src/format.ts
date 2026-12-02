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

export function scoreColor(score: number | null): ScoreColor {
  if (score === null) return "none";
  if (score >= 80) return "high";
  if (score >= 60) return "mid";
  return "low";
}
