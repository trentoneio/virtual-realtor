import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ListingOut } from "../types";

vi.mock("react-leaflet", () => ({
  MapContainer: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="map">{children}</div>
  ),
  TileLayer: ({ url, attribution }: { url: string; attribution: string }) => (
    <div data-testid="tiles" data-url={url}>
      {attribution}
    </div>
  ),
  Marker: ({
    eventHandlers,
    position,
  }: {
    eventHandlers?: { click: () => void };
    position: number[];
  }) => <button data-testid="marker" onClick={eventHandlers?.click}>{position.join(",")}</button>,
  Tooltip: () => null,
  useMap: () => ({ setView: vi.fn(), fitBounds: vi.fn() }),
}));

import MapView from "./MapView";

const base = { score: 80 } as ListingOut;
const a = { ...base, listing_id: 1, address: "A", lat: 1, lon: 2 } as ListingOut;
const b = { ...base, listing_id: 2, address: "B", lat: null, lon: null } as ListingOut;

describe("MapView", () => {
  it("pins only listings with coordinates and credits OSM", () => {
    render(
      <MapView
        listings={[a, b]}
        destinations={[{ label: "Alex", lat: 3, lon: 4 }]}
        selectedId={null}
        onSelect={() => {}}
      />,
    );
    // one listing pin + one destination marker
    expect(screen.getAllByTestId("marker")).toHaveLength(2);
    expect(screen.getByText("© OpenStreetMap contributors")).toBeInTheDocument();
    expect(screen.getByTestId("tiles").dataset.url).toContain("tile.openstreetmap.org");
  });

  it("selects a listing when its pin is clicked", () => {
    const onSelect = vi.fn();
    render(<MapView listings={[a]} destinations={[]} selectedId={null} onSelect={onSelect} />);
    fireEvent.click(screen.getByTestId("marker"));
    expect(onSelect).toHaveBeenCalledWith(1);
  });
});
