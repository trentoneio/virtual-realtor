import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import CriterionControl from "./CriterionControl";
import type { NumericCriterion } from "../types";

const base: NumericCriterion = {
  mode: "ignore",
  importance: 3,
  ideal: null,
  still_ok: null,
  direction: "lower",
};

describe("CriterionControl", () => {
  it("hides the value inputs when ignored", () => {
    render(<CriterionControl label="Price" value={base} onChange={() => {}} />);
    expect(screen.queryByLabelText("Price ideal")).toBeNull();
    expect(screen.queryByLabelText("Price still OK")).toBeNull();
    expect(screen.queryByLabelText("Price limit")).toBeNull();
  });

  it("shows only the limit for a dealbreaker", () => {
    render(
      <CriterionControl
        label="Price"
        value={{ ...base, mode: "dealbreaker" }}
        onChange={() => {}}
      />,
    );
    expect(screen.getByLabelText("Price limit")).toBeInTheDocument();
    expect(screen.queryByLabelText("Price ideal")).toBeNull();
  });

  it("reveals ideal, still OK and importance for a preference", () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <CriterionControl label="Price" value={base} onChange={onChange} />,
    );
    fireEvent.change(screen.getByLabelText("Price mode"), {
      target: { value: "preference" },
    });
    expect(onChange).toHaveBeenCalledWith({ ...base, mode: "preference" });
    rerender(
      <CriterionControl
        label="Price"
        value={{ ...base, mode: "preference" }}
        onChange={onChange}
      />,
    );
    expect(screen.getByLabelText("Price ideal")).toBeInTheDocument();
    expect(screen.getByLabelText("Price still OK")).toBeInTheDocument();
    expect(screen.getByLabelText("Price importance")).toBeInTheDocument();
  });

  it("says which end of the importance scale counts most", () => {
    render(
      <CriterionControl
        label="Price"
        value={{ ...base, mode: "preference" }}
        onChange={() => {}}
      />,
    );
    const options = Array.from(
      (screen.getByLabelText("Price importance") as HTMLSelectElement).options,
    ).map((o) => o.textContent);
    expect(options).toEqual(["1 (lowest)", "2", "3", "4", "5 (highest)"]);
  });

  it("parses numeric input and clears to null", () => {
    const onChange = vi.fn();
    render(
      <CriterionControl
        label="Price"
        unit="$"
        value={{ ...base, mode: "dealbreaker", still_ok: 5 }}
        onChange={onChange}
      />,
    );
    fireEvent.change(screen.getByLabelText("Price limit"), {
      target: { value: "450000" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ still_ok: 450000 }),
    );
    fireEvent.change(screen.getByLabelText("Price limit"), {
      target: { value: "" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ still_ok: null }),
    );
  });

  it("offers direction only when allowed", () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <CriterionControl label="Stories" value={base} onChange={onChange} />,
    );
    expect(screen.queryByLabelText("Stories direction")).toBeNull();
    rerender(
      <CriterionControl
        label="Stories"
        value={base}
        onChange={onChange}
        allowDirection
      />,
    );
    fireEvent.change(screen.getByLabelText("Stories direction"), {
      target: { value: "higher" },
    });
    expect(onChange).toHaveBeenCalledWith({ ...base, direction: "higher" });
  });

  it("shows an inline error", () => {
    render(
      <CriterionControl
        label="Price"
        value={base}
        onChange={() => {}}
        error="still_ok is required"
      />,
    );
    expect(screen.getByText("still_ok is required")).toBeInTheDocument();
  });
});
