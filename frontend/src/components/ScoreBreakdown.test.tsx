import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ScoreBreakdown from "./ScoreBreakdown";

describe("ScoreBreakdown", () => {
  it("draws the API's 0–1 sub-score as a percentage bar", () => {
    const { container } = render(
      <ScoreBreakdown
        items={[
          { key: "beds", label: "Bedrooms", value: 3, sub_score: 0.5, weight: 3, ignored: false },
          { key: "sqft", label: "Size", value: 2000, sub_score: 1, weight: 2, ignored: false },
        ]}
      />,
    );
    const bars = container.querySelectorAll<HTMLElement>(".bar i");
    expect([...bars].map((b) => b.style.width)).toEqual(["50%", "100%"]);
  });
});
