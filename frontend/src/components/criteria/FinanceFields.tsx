import { useState } from "react";
import type { Finance } from "../../types";
import NumberField from "./NumberField";

interface Props {
  value: Finance;
  onChange: (v: Finance) => void;
  error?: string;
}

export default function FinanceFields({ value, onChange, error }: Props) {
  // Explicit so that clearing the field to retype doesn't flip the mode.
  const [asPercent, setAsPercent] = useState(
    value.down_payment_amount === null,
  );
  const set = (p: Partial<Finance>) => onChange({ ...value, ...p });
  const req = (n: number | null) => n ?? 0;
  return (
    <div>
      <div className="criterion-row">
        <label className="field">
          <span>Down payment as</span>
          <select
            aria-label="Down payment type"
            value={asPercent ? "percent" : "amount"}
            onChange={(e) => {
              const percent = e.target.value === "percent";
              setAsPercent(percent);
              set(
                percent
                  ? { down_payment_percent: 20, down_payment_amount: null }
                  : { down_payment_amount: 0, down_payment_percent: null },
              );
            }}
          >
            <option value="percent">Percent of price</option>
            <option value="amount">Dollar amount</option>
          </select>
        </label>
        {asPercent ? (
          <NumberField
            label="Down payment"
            unit="%"
            value={value.down_payment_percent}
            onChange={(n) => set({ down_payment_percent: n })}
          />
        ) : (
          <NumberField
            label="Down payment"
            unit="$"
            value={value.down_payment_amount}
            onChange={(n) => set({ down_payment_amount: n })}
          />
        )}
      </div>
      <div className="criterion-row">
        <NumberField
          label="Interest rate"
          unit="%"
          step="any"
          value={value.interest_rate_percent}
          onChange={(n) => set({ interest_rate_percent: req(n) })}
        />
        <NumberField
          label="Loan term"
          unit="years"
          value={value.term_years}
          onChange={(n) => set({ term_years: req(n) })}
        />
        <NumberField
          label="Property tax rate"
          unit="%"
          step="any"
          value={value.property_tax_rate_percent}
          onChange={(n) => set({ property_tax_rate_percent: req(n) })}
        />
        <NumberField
          label="Insurance per year"
          unit="$"
          value={value.insurance_annual}
          onChange={(n) => set({ insurance_annual: req(n) })}
        />
        <NumberField
          label="PMI rate"
          unit="%"
          step="any"
          value={value.pmi_rate_percent}
          onChange={(n) => set({ pmi_rate_percent: req(n) })}
        />
      </div>
      <p className="muted">
        Tax rate is used only when a listing has no tax figure; PMI applies
        when the down payment is under 20%. Payments are shown as est.
      </p>
      {error && <div className="error field-error">{error}</div>}
    </div>
  );
}
