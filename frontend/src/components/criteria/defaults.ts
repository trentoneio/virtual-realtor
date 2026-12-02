import type { Criteria, NumericCriterion, SearchIn } from "../../types";

const crit = (direction: "lower" | "higher"): NumericCriterion => ({
  mode: "ignore",
  importance: 3,
  ideal: null,
  still_ok: null,
  direction,
});

/** Starting values for a new search; directions match the backend. */
export function defaultSearch(): SearchIn {
  const criteria: Criteria = {
    locations: [""],
    price: crit("lower"),
    monthly_payment: crit("lower"),
    beds: crit("higher"),
    baths: crit("higher"),
    sqft: crit("higher"),
    lot_sqft: crit("higher"),
    year_built: crit("higher"),
    stories: crit("lower"),
    parking_spaces: crit("higher"),
    max_hoa: crit("lower"),
    home_type: { mode: "ignore", importance: 3, accepted: [] },
    commutes: [],
    rush_hour_padding_percent: 0,
    keywords: [],
    finance: {
      down_payment_amount: null,
      down_payment_percent: 20,
      interest_rate_percent: 6.5,
      term_years: 30,
      property_tax_rate_percent: 1.0,
      insurance_annual: 1500,
      pmi_rate_percent: 0.5,
    },
  };
  return {
    name: "",
    criteria,
    quick_interval_hours: 4,
    sweep_interval_hours: 24,
    ntfy_topic: null,
    email_to: null,
    price_drop_threshold: 0,
  };
}
