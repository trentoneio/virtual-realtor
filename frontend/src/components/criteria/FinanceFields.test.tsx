import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import FinanceFields from "./FinanceFields";
import { defaultSearch } from "./defaults";
import type { Finance } from "../../types";

function Harness({ onValue }: { onValue: (f: Finance) => void }) {
  const [v, setV] = useState<Finance>(defaultSearch().criteria.finance);
  return (
    <FinanceFields
      value={v}
      onChange={(f) => {
        setV(f);
        onValue(f);
      }}
    />
  );
}

describe("FinanceFields", () => {
  it("keeps percent mode when the percent is cleared and retyped", () => {
    let last: Finance | undefined;
    render(<Harness onValue={(f) => (last = f)} />);
    const input = screen.getByLabelText("Down payment");
    fireEvent.change(input, { target: { value: "" } });
    expect(screen.getByLabelText("Down payment type")).toHaveValue("percent");
    fireEvent.change(screen.getByLabelText("Down payment"), {
      target: { value: "15" },
    });
    expect(last?.down_payment_percent).toBe(15);
    expect(last?.down_payment_amount).toBeNull();
  });

  it("keeps amount mode when the amount is cleared and retyped", () => {
    let last: Finance | undefined;
    render(<Harness onValue={(f) => (last = f)} />);
    fireEvent.change(screen.getByLabelText("Down payment type"), {
      target: { value: "amount" },
    });
    fireEvent.change(screen.getByLabelText("Down payment"), {
      target: { value: "" },
    });
    expect(screen.getByLabelText("Down payment type")).toHaveValue("amount");
    fireEvent.change(screen.getByLabelText("Down payment"), {
      target: { value: "50000" },
    });
    expect(last?.down_payment_amount).toBe(50000);
    expect(last?.down_payment_percent).toBeNull();
  });
});
