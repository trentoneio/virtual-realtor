import type { FieldError } from "../../api";

/** Paths the form renders inline; anything else goes in the summary. */
const SHOWN_PREFIXES = [
  "name",
  "quick_interval_hours",
  "sweep_interval_hours",
  "ntfy_topic",
  "email_to",
  "price_drop_threshold",
  "criteria.locations",
  "criteria.price",
  "criteria.monthly_payment",
  "criteria.beds",
  "criteria.baths",
  "criteria.sqft",
  "criteria.lot_sqft",
  "criteria.year_built",
  "criteria.stories",
  "criteria.parking_spaces",
  "criteria.max_hoa",
  "criteria.home_type",
  "criteria.commutes.",
  "criteria.rush_hour_padding_percent",
  "criteria.keywords",
  "criteria.finance",
];

function under(path: string, prefix: string): boolean {
  return (
    path === prefix ||
    path.startsWith(prefix.endsWith(".") ? prefix : prefix + ".")
  );
}

/** Joined messages of server errors at or below `prefix`. */
export function errorsFor(
  errors: FieldError[],
  prefix: string,
): string | undefined {
  const hits = errors.filter((e) => under(e.path, prefix));
  return hits.length ? hits.map((e) => e.message).join("; ") : undefined;
}

export function unmatchedErrors(errors: FieldError[]): FieldError[] {
  return errors.filter((e) => !SHOWN_PREFIXES.some((p) => under(e.path, p)));
}
