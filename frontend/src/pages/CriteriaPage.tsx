import { useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError, useCreateSearch, useSearch, useUpdateSearch } from "../api";
import CommuteEditor from "../components/CommuteEditor";
import CriterionControl from "../components/CriterionControl";
import { defaultSearch } from "../components/criteria/defaults";
import FinanceFields from "../components/criteria/FinanceFields";
import { errorsFor, unmatchedErrors } from "../components/criteria/formErrors";
import HomeTypeControl from "../components/criteria/HomeTypeControl";
import KeywordsEditor from "../components/criteria/KeywordsEditor";
import LocationsEditor from "../components/criteria/LocationsEditor";
import NumberField from "../components/criteria/NumberField";
import type { Criteria, Mode, NumericCriterion, SearchIn } from "../types";

type NumericKey = {
  [K in keyof Criteria]: Criteria[K] extends NumericCriterion ? K : never;
}[keyof Criteria];

const BUDGET: [NumericKey, string, string][] = [
  ["price", "Price", "$"],
  ["monthly_payment", "Monthly payment (est.)", "$"],
];
const HOME: [NumericKey, string, string | undefined][] = [
  ["beds", "Bedrooms", undefined],
  ["baths", "Bathrooms", undefined],
  ["sqft", "Square footage", "sqft"],
  ["lot_sqft", "Lot size", "sqft"],
  ["year_built", "Year built", "year"],
  ["stories", "Stories", undefined],
  ["parking_spaces", "Parking spaces", undefined],
  ["max_hoa", "HOA", "$ per month"],
];

const HINTS: Partial<Record<NumericKey, Partial<Record<Mode, string>>>> = {
  year_built: {
    dealbreaker: "Homes built in or after this year pass; older homes are dropped.",
    preference:
      "Newer is better. Built in or after the ideal year earns full points, falling to none at the still OK year.",
  },
};

const LOCATIONS_BUSY_HINT =
  "A check is running — change the locations when it finishes.";

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

function SearchForm({
  initial,
  id,
  checkRunning = false,
}: {
  initial: SearchIn;
  id?: number;
  checkRunning?: boolean;
}) {
  const navigate = useNavigate();
  const create = useCreateSearch();
  const update = useUpdateSearch(id ?? 0);
  const [form, setForm] = useState<SearchIn>(initial);
  const [commutesValid, setCommutesValid] = useState(true);
  const [error, setError] = useState<ApiError | Error | null>(null);

  const c = form.criteria;
  const setCriteria = (p: Partial<Criteria>) =>
    setForm((f) => ({ ...f, criteria: { ...f.criteria, ...p } }));
  const setTop = (p: Partial<SearchIn>) => setForm((f) => ({ ...f, ...p }));

  const fieldErrors = error instanceof ApiError ? error.fieldErrors : [];
  // The API refuses location edits while a check or rescore runs.
  const busyError =
    error instanceof ApiError && error.code === "check_running"
      ? error.message
      : null;
  const unmatched = unmatchedErrors(fieldErrors);
  const errFor = (path: string) => errorsFor(fieldErrors, path);
  // The busy message is shown in the search area instead.
  const showSummary =
    error !== null &&
    busyError === null &&
    (unmatched.length > 0 || fieldErrors.length === 0);

  const locations = c.locations.map((l) => l.trim()).filter(Boolean);
  const initialLocations = initial.criteria.locations
    .map((l) => l.trim())
    .filter(Boolean);
  const locationsBusy =
    checkRunning && !sameList(locations, initialLocations);
  const blockers = [
    form.name.trim() === "" && "Give the search a name.",
    locations.length === 0 && "Add at least one location.",
    !commutesValid && "Find a match for every commute address.",
    locationsBusy && LOCATIONS_BUSY_HINT,
  ].filter((b): b is string => b !== false);
  const busy = create.isPending || update.isPending;

  async function save() {
    setError(null);
    // Only SearchIn fields: an edited SearchOut also carries server state.
    const body: SearchIn = {
      name: form.name.trim(),
      criteria: { ...c, locations },
      quick_interval_hours: form.quick_interval_hours,
      sweep_interval_hours: form.sweep_interval_hours,
      ntfy_topic: form.ntfy_topic?.trim() || null,
      email_to: form.email_to?.trim() || null,
      price_drop_threshold: form.price_drop_threshold,
    };
    try {
      const saved =
        id === undefined
          ? await create.mutateAsync(body)
          : await update.mutateAsync(body);
      navigate(`/searches/${saved.id}`);
    } catch (e) {
      setError(e instanceof Error ? e : new Error("Save failed."));
    }
  }

  const numeric = (key: NumericKey, label: string, unit?: string) => (
    <CriterionControl
      key={key}
      label={label}
      unit={unit}
      allowDirection={key === "stories"}
      hint={HINTS[key]}
      value={c[key]}
      onChange={(v) => setCriteria({ [key]: v })}
      error={errFor(`criteria.${key}`)}
    />
  );

  return (
    <form
      className="page"
      onSubmit={(e) => {
        e.preventDefault();
        if (blockers.length === 0) void save();
      }}
    >
      <h1>{id === undefined ? "New search" : "Edit search"}</h1>
      {error && showSummary && (
        <div className="card error" role="alert">
          {unmatched.length > 0 ? (
            <ul>
              {unmatched.map((u, i) => (
                <li key={i}>
                  {u.path ? `${u.path}: ` : ""}
                  {u.message}
                </li>
              ))}
            </ul>
          ) : (
            error.message
          )}
        </div>
      )}

      <Section title="Name">
        <input
          aria-label="Search name"
          value={form.name}
          placeholder="e.g. Family home search"
          onChange={(e) => setTop({ name: e.target.value })}
        />
        {errFor("name") && <div className="error field-error">{errFor("name")}</div>}
      </Section>

      <Section title="Search area">
        <LocationsEditor
          value={c.locations}
          onChange={(locations) => setCriteria({ locations })}
          error={busyError ?? errFor("criteria.locations")}
        />
      </Section>

      <Section title="Budget & financing">
        {BUDGET.map(([k, l, u]) => numeric(k, l, u))}
        <FinanceFields
          value={c.finance}
          onChange={(finance) => setCriteria({ finance })}
          error={errFor("criteria.finance")}
        />
      </Section>

      <Section title="The home">
        <HomeTypeControl
          value={c.home_type}
          onChange={(home_type) => setCriteria({ home_type })}
          error={errFor("criteria.home_type")}
        />
        {HOME.map(([k, l, u]) => numeric(k, l, u))}
      </Section>

      <Section title="Commutes">
        <CommuteEditor
          value={c.commutes}
          onChange={(commutes) => setCriteria({ commutes })}
          onValidityChange={setCommutesValid}
          errorFor={errFor}
        />
        <NumberField
          label="Rush-hour padding (estimate)"
          unit="%"
          min={0}
          value={c.rush_hour_padding_percent}
          onChange={(n) => setCriteria({ rush_hour_padding_percent: n ?? 0 })}
          error={errFor("criteria.rush_hour_padding_percent")}
        />
      </Section>

      <Section title="Must-have features">
        <KeywordsEditor
          value={c.keywords}
          onChange={(keywords) => setCriteria({ keywords })}
          errorFor={errFor}
        />
      </Section>

      <Section title="Checks & notifications">
        <div className="criterion-row">
          <NumberField
            label="Quick check every"
            unit="hours (min 1)"
            min={1}
            value={form.quick_interval_hours}
            onChange={(n) => setTop({ quick_interval_hours: n ?? 0 })}
            error={errFor("quick_interval_hours")}
          />
          <NumberField
            label="Full sweep every"
            unit="hours (min 24)"
            min={24}
            value={form.sweep_interval_hours}
            onChange={(n) => setTop({ sweep_interval_hours: n ?? 0 })}
            error={errFor("sweep_interval_hours")}
          />
        </div>
        <div className="criterion-row">
          <label className="field">
            <span>ntfy topic</span>
            <input
              value={form.ntfy_topic ?? ""}
              onChange={(e) => setTop({ ntfy_topic: e.target.value })}
            />
          </label>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              value={form.email_to ?? ""}
              onChange={(e) => setTop({ email_to: e.target.value })}
            />
          </label>
        </div>
        {(errFor("ntfy_topic") || errFor("email_to")) && (
          <div className="error field-error">
            {[errFor("ntfy_topic"), errFor("email_to")].filter(Boolean).join("; ")}
          </div>
        )}
        <NumberField
          label="Price-drop alert threshold"
          unit="$ (0 = off)"
          min={0}
          value={form.price_drop_threshold}
          onChange={(n) => setTop({ price_drop_threshold: n ?? 0 })}
          error={errFor("price_drop_threshold")}
        />
      </Section>

      {blockers.length > 0 && (
        <ul className="muted">
          {blockers.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}
      <button
        type="submit"
        className="btn btn-primary"
        disabled={blockers.length > 0 || busy}
      >
        {busy ? "Saving…" : "Save"}
      </button>
    </form>
  );
}

function EditLoader({ id }: { id: number }) {
  const search = useSearch(id);
  if (search.isPending) {
    return (
      <div className="page">
        <p className="muted">Loading…</p>
      </div>
    );
  }
  if (search.error) {
    return (
      <div className="page">
        <p className="error">{search.error.message}</p>
      </div>
    );
  }
  return (
    <SearchForm
      initial={search.data}
      id={id}
      checkRunning={search.data.check_running}
    />
  );
}

export default function CriteriaPage() {
  const { id } = useParams();
  if (id === undefined) return <SearchForm initial={defaultSearch()} />;
  return <EditLoader id={Number(id)} />;
}
