import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ScoreBadge from "./ScoreBadge";

describe("ScoreBadge", () => {
  it("renders the rounded score with its colour class", () => {
    render(<ScoreBadge score={91} />);
    expect(screen.getByText("91")).toHaveClass("score-high");
  });
  it("keeps one decimal when the score has one", () => {
    render(<ScoreBadge score={73.5} />);
    expect(screen.getByText("73.5")).toHaveClass("score-mid");
  });
  it("renders a dash when unscored", () => {
    render(<ScoreBadge score={null} />);
    expect(screen.getByText("—")).toHaveClass("score-none");
  });
});
