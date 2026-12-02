// Mirrors backend/realtor/domain/criteria.py and backend/realtor/api/schemas.py.
// Field names match the JSON exactly (snake_case).

export type Mode = "ignore" | "dealbreaker" | "preference";
export type Direction = "lower" | "higher";
export type TravelMode = "drive" | "cycle" | "walk";

export interface NumericCriterion {
  mode: Mode;
  importance: number; // 1-5
  ideal: number | null;
  still_ok: number | null;
  direction: Direction;
}

export interface HomeTypeCriterion {
  mode: Mode;
  importance: number;
  accepted: string[];
}

export interface KeywordCriterion {
  keyword: string;
  mode: Exclude<Mode, "ignore">;
  importance: number;
}

export interface Commute {
  label: string;
  address: string;
  lat: number;
  lon: number;
  travel_mode: TravelMode;
  arrival_time: string | null; // "HH:MM[:SS]"
  criterion: NumericCriterion;
}

export interface Finance {
  down_payment_amount: number | null;
  down_payment_percent: number | null;
  interest_rate_percent: number;
  term_years: number;
  property_tax_rate_percent: number;
  insurance_annual: number;
  pmi_rate_percent: number;
}

export interface Criteria {
  locations: string[];
  price: NumericCriterion;
  monthly_payment: NumericCriterion;
  beds: NumericCriterion;
  baths: NumericCriterion;
  sqft: NumericCriterion;
  lot_sqft: NumericCriterion;
  year_built: NumericCriterion;
  stories: NumericCriterion;
  parking_spaces: NumericCriterion;
  max_hoa: NumericCriterion;
  home_type: HomeTypeCriterion;
  commutes: Commute[];
  rush_hour_padding_percent: number;
  keywords: KeywordCriterion[];
  finance: Finance;
}

export interface SearchIn {
  name: string;
  criteria: Criteria;
  quick_interval_hours: number;
  sweep_interval_hours: number;
  ntfy_topic: string | null;
  email_to: string | null;
  price_drop_threshold: number;
}

export interface SearchOut extends SearchIn {
  id: number;
  last_quick_at: string | null; // ISO datetime
  last_sweep_at: string | null;
  next_check_at: string;
  last_error: string | null;
  // The last sweep was incomplete (a note, not an error).
  last_warning: string | null;
  check_running: boolean;
}

export interface GeocodeOut {
  lat: number;
  lon: number;
  label: string;
}

export interface CheckOut {
  job_id: number;
}

export interface PaymentOut {
  total: number;
  principal_interest: number;
  tax: number;
  insurance: number;
  pmi: number;
  hoa: number;
}

export interface BreakdownOut {
  key: string;
  label: string;
  value: number | string | null;
  sub_score: number | null;
  weight: number;
  ignored: boolean;
  mode: "dealbreaker" | "preference" | "bonus"; // bonus: the price edge
  // null: stored before the outcome was recorded (unknown, never a pass).
  failed: boolean | null;
}

export interface CommuteOut {
  label: string;
  // null when the routing service had no time; the UI shows "unavailable".
  minutes: number | null;
  estimated: boolean;
  padded: boolean;
}

export type TagKind = "new" | "price_drop" | "resurfaced" | "off_market";

export interface TagOut {
  kind: TagKind;
  amount: number | null;
}

export type ListingStatus = "new" | "seen" | "favorited" | "ruled_out";
export type SettableStatus = Exclude<ListingStatus, "new">;

export interface ListingOut {
  listing_id: number;
  address: string;
  price: number | null;
  payment: PaymentOut | null;
  beds: number | null;
  baths: number | null;
  sqft: number | null;
  home_type: string | null;
  photo_url: string | null;
  url: string | null;
  lat: number | null;
  lon: number | null;
  score: number | null;
  breakdown: BreakdownOut[];
  notes: string[];
  commutes: CommuteOut[];
  status: string;
  off_market: boolean;
  tags: TagOut[];
}

export type Tab = "new" | "all" | "shortlist" | "ruled_out";

export interface TabCounts {
  new: number;
  all: number;
  shortlist: number;
  ruled_out: number;
}

export interface ListingsOut {
  counts: TabCounts;
  listings: ListingOut[]; // the requested page only
  page: number; // 1-based; the API clamps a page past the end to the last
  page_size: number;
  total: number; // homes in the requested tab
}

export interface StatusIn {
  status: SettableStatus;
}

export interface MarkSeenOut {
  updated: number;
}

export interface AuthStatus {
  enabled: boolean;
  setup_required: boolean;
  authenticated: boolean;
  username: string | null;
}

export interface LoginIn {
  username: string;
  password: string;
}

export interface SetupIn extends LoginIn {
  confirm: string;
  code: string;
}
