import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ListingOut } from "../types";
import ListingCard from "./ListingCard";

function make(over: Partial<ListingOut> = {}): ListingOut {
  return {
    listing_id: 1,
    address: "412 Maple St",
    price: 389000,
    payment: { total: 2410, principal_interest: 0, tax: 0, insurance: 0, pmi: 0, hoa: 0 },
    beds: 3,
    baths: 2,
    sqft: 1620,
    home_type: "Townhome",
    photo_url: "https://img/x.jpg",
    url: "https://realtor.com/x",
    lat: 1,
    lon: 2,
    score: 91,
    breakdown: [
      { key: "beds", label: "Bedrooms", value: 3, sub_score: 1, weight: 3, ignored: false, mode: "preference", failed: false },
      { key: "hoa", label: "HOA", value: null, sub_score: null, weight: 0, ignored: true, mode: "dealbreaker", failed: false },
      { key: "lot", label: "Lot size", value: null, sub_score: null, weight: 2, ignored: true, mode: "preference", failed: false },
    ],
    notes: ["⚠ Lot size not listed: ignored in this score"],
    commutes: [{ label: "Alex", minutes: 31, estimated: true, padded: true }],
    status: "seen",
    off_market: false,
    tags: [],
    ...over,
  };
}

const noop = () => {};

describe("ListingCard", () => {
  it("shows notes, breakdown and commute when selected", () => {
    render(<ListingCard listing={make()} selected onSelect={noop} onStatus={noop} />);
    expect(screen.getByText("⚠ Lot size not listed: ignored in this score")).toBeInTheDocument();
    expect(screen.getByText("Alex ~31 min*")).toBeInTheDocument();
    expect(screen.getByText(/~\$2,410\/mo est\./)).toBeInTheDocument();
    expect(screen.getByText("⚠ couldn't verify")).toBeInTheDocument();
    expect(screen.getByText("ignored (not listed)")).toBeInTheDocument();
  });

  it("hides notes when not selected", () => {
    render(<ListingCard listing={make()} selected={false} onSelect={noop} onStatus={noop} />);
    expect(screen.queryByText(/Lot size not listed/)).toBeNull();
  });

  it("shows the resurfaced tag", () => {
    const l = make({ tags: [{ kind: "resurfaced", amount: 15000 }] });
    render(<ListingCard listing={l} selected={false} onSelect={noop} onStatus={noop} />);
    expect(screen.getByText("PRICE ↓ $15,000 since you ruled it out")).toBeInTheDocument();
  });

  it("shows the price drop and off market tags", () => {
    const l = make({
      tags: [
        { kind: "price_drop", amount: 15000 },
        { kind: "off_market", amount: null },
      ],
    });
    render(<ListingCard listing={l} selected={false} onSelect={noop} onStatus={noop} />);
    expect(screen.getByText("PRICE ↓ $15,000")).toBeInTheDocument();
    expect(screen.getByText("OFF MARKET")).toBeInTheDocument();
  });

  it("rules out via the action button", () => {
    const onStatus = vi.fn();
    render(<ListingCard listing={make()} selected onSelect={noop} onStatus={onStatus} />);
    fireEvent.click(screen.getByText("✕ Rule out"));
    expect(onStatus).toHaveBeenCalledWith("ruled_out");
  });

  it("posts seen once when a new card is selected", () => {
    const onStatus = vi.fn();
    const { rerender } = render(
      <ListingCard listing={make({ status: "new" })} selected onSelect={noop} onStatus={onStatus} />,
    );
    rerender(
      <ListingCard listing={make({ status: "new" })} selected onSelect={noop} onStatus={onStatus} />,
    );
    expect(onStatus).toHaveBeenCalledTimes(1);
    expect(onStatus).toHaveBeenCalledWith("seen");
  });

  it("retries marking seen on the next open after a failure", async () => {
    const onStatus = vi.fn().mockRejectedValueOnce(new Error("boom"));
    const card = (selected: boolean) => (
      <ListingCard listing={make({ status: "new" })} selected={selected} onSelect={noop} onStatus={onStatus} />
    );
    const { rerender } = render(card(true));
    await waitFor(() => expect(onStatus).toHaveBeenCalledTimes(1));
    rerender(card(false));
    rerender(card(true));
    await waitFor(() => expect(onStatus).toHaveBeenCalledTimes(2));
  });

  it("never shows a check mark on a favorite's failed commute dealbreaker", () => {
    const commute = {
      key: "commute:Alex", label: "Commute (Alex)", value: 45, sub_score: null,
      weight: 0, ignored: false, mode: "dealbreaker" as const,
    };
    const l = make({ status: "favorited", score: null, breakdown: [{ ...commute, failed: true }] });
    const { unmount } = render(<ListingCard listing={l} selected onSelect={noop} onStatus={noop} />);
    expect(screen.getByText("Dealbreaker ✗ fails")).toBeInTheDocument();
    expect(screen.queryByText("Dealbreaker ✓")).toBeNull();
    unmount();

    // Stored before the outcome was recorded: unknown until rescored.
    const legacy = make({ status: "favorited", score: null, breakdown: [{ ...commute, failed: null }] });
    render(<ListingCard listing={legacy} selected onSelect={noop} onStatus={noop} />);
    expect(screen.getByText("⚠ couldn't verify")).toBeInTheDocument();
    expect(screen.queryByText("Dealbreaker ✓")).toBeNull();
  });

  it("renders a placeholder without a photo", () => {
    render(
      <ListingCard listing={make({ photo_url: null })} selected={false} onSelect={noop} onStatus={noop} />,
    );
    expect(screen.getByTestId("photo-placeholder")).toBeInTheDocument();
  });
});
