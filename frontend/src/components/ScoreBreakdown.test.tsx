import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ScoreBreakdown from "./ScoreBreakdown";

describe("ScoreBreakdown", () => {
  it("draws the API's 0–1 sub-score as a percentage bar", () => {
    const { container } = render(
      <ScoreBreakdown
        items={[
          { key: "beds", label: "Bedrooms", value: 3, sub_score: 0.5, weight: 3, ignored: false, mode: "preference", failed: false },
          { key: "sqft", label: "Size", value: 2000, sub_score: 1, weight: 2, ignored: false, mode: "preference", failed: false },
        ]}
      />,
    );
    const bars = container.querySelectorAll<HTMLElement>(".bar i");
    expect([...bars].map((b) => b.style.width)).toEqual(["50%", "100%"]);
  });

  it("marks dealbreakers as passed, failed or unverified", () => {
    const db = { sub_score: null, weight: 0, mode: "dealbreaker" as const };
    const { getByText } = render(
      <ScoreBreakdown
        items={[
          { ...db, key: "price", label: "Price", value: 1, ignored: false, failed: false },
          { ...db, key: "commute:A", label: "Commute (A)", value: 50, ignored: false, failed: true },
          { ...db, key: "hoa", label: "HOA", value: null, ignored: true, failed: false },
        ]}
      />,
    );
    expect(getByText("Dealbreaker ✓")).toBeInTheDocument();
    expect(getByText("Dealbreaker ✗ fails")).toBeInTheDocument();
    expect(getByText("⚠ couldn't verify")).toBeInTheDocument();
  });

  it("shows a check mark only for a known pass", () => {
    const db = { sub_score: null, weight: 0, mode: "dealbreaker" as const, ignored: false };
    const { getAllByText, queryByText } = render(
      <ScoreBreakdown
        items={[
          // Outcome missing (stored before it was recorded).
          { ...db, key: "a", label: "A", value: 1, failed: null },
          // Value unknown but not flagged as ignored.
          { ...db, key: "b", label: "B", value: null, failed: false },
        ]}
      />,
    );
    expect(getAllByText("⚠ couldn't verify")).toHaveLength(2);
    expect(queryByText("Dealbreaker ✓")).toBeNull();
  });

  it("shows the price edge as a bonus line, not a bar", () => {
    const { container, getByText } = render(
      <ScoreBreakdown
        items={[
          { key: "price_edge", label: "Price edge", value: 1.2, sub_score: null, weight: 0, ignored: false, mode: "bonus", failed: false },
        ]}
      />,
    );
    expect(getByText("+1.2 bonus for a lower price")).toBeInTheDocument();
    expect(container.querySelector(".bar")).toBeNull();
    expect(container.querySelector(".dots")).toBeNull();
  });

  it("skips a zero price edge stored by older scoring", () => {
    const { container } = render(
      <ScoreBreakdown
        items={[
          { key: "price_edge", label: "Price edge", value: 0, sub_score: null, weight: 0, ignored: false, mode: "bonus", failed: false },
        ]}
      />,
    );
    expect(container.textContent).not.toContain("Price edge");
  });
});
