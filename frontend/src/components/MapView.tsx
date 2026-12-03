import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useMemo } from "react";
import { MapContainer, Marker, TileLayer, Tooltip, useMap } from "react-leaflet";
import { scoreColor } from "../format";
import type { Commute, ListingOut } from "../types";

const US_CENTER: L.LatLngTuple = [39.5, -98.35];

interface Props {
  listings: ListingOut[];
  destinations: Pick<Commute, "label" | "lat" | "lon">[];
  selectedId: number | null;
  onSelect: (id: number) => void;
}

function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

function pinIcon(l: ListingOut, selected: boolean): L.DivIcon {
  const text = l.score === null ? "—" : String(Math.round(l.score));
  return L.divIcon({
    className: "",
    html: `<span class="pin score-${scoreColor(l.score)}${selected ? " pin-selected" : ""}">${text}</span>`,
    iconSize: [40, 24],
    iconAnchor: [20, 12],
  });
}

function destIcon(label: string): L.DivIcon {
  return L.divIcon({
    className: "",
    html: `<span class="pin pin-dest">${esc(label)}</span>`,
    iconSize: undefined,
    iconAnchor: [0, 12],
  });
}

function FitBounds({ points }: { points: L.LatLngTuple[] }) {
  const map = useMap();
  const key = JSON.stringify(points);
  useEffect(() => {
    if (points.length === 0) map.setView(US_CENTER, 4);
    else if (points.length === 1) map.setView(points[0], 13);
    else map.fitBounds(L.latLngBounds(points), { padding: [30, 30] });
    // `key` captures the points' content.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, key]);
  return null;
}

export default function MapView({ listings, destinations, selectedId, onSelect }: Props) {
  const pins = useMemo(
    () => listings.filter((l) => l.lat !== null && l.lon !== null),
    [listings],
  );
  const points = useMemo<L.LatLngTuple[]>(
    () => [
      ...pins.map((l) => [l.lat!, l.lon!] as L.LatLngTuple),
      ...destinations.map((d) => [d.lat, d.lon] as L.LatLngTuple),
    ],
    [pins, destinations],
  );

  return (
    <MapContainer center={US_CENTER} zoom={4} className="map" scrollWheelZoom>
      <TileLayer
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution="© OpenStreetMap contributors"
        // The page sends no Referer; OSM's tile servers refuse requests
        // without one, so tiles send just this site's origin.
        referrerPolicy="strict-origin-when-cross-origin"
      />
      <FitBounds points={points} />
      {destinations.map((d) => (
        <Marker key={d.label} position={[d.lat, d.lon]} icon={destIcon(d.label)}>
          <Tooltip>{d.label}</Tooltip>
        </Marker>
      ))}
      {pins.map((l) => (
        <Marker
          key={l.listing_id}
          position={[l.lat!, l.lon!]}
          icon={pinIcon(l, l.listing_id === selectedId)}
          zIndexOffset={l.listing_id === selectedId ? 1000 : 0}
          eventHandlers={{ click: () => onSelect(l.listing_id) }}
        >
          <Tooltip>{l.address}</Tooltip>
        </Marker>
      ))}
    </MapContainer>
  );
}
