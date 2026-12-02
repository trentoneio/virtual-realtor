import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type {
  CheckOut,
  GeocodeOut,
  ListingOut,
  ListingsOut,
  MarkSeenOut,
  SearchIn,
  SearchOut,
  SettableStatus,
  Tab,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Turn a FastAPI error body into a readable message (`detail`). */
function detailMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (d as { msg?: unknown })?.msg)
      .filter((m): m is string => typeof m === "string");
    if (msgs.length) return msgs.join("; ");
  }
  return fallback;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Couldn't reach the server — check your connection.");
  }
  if (!res.ok) {
    let parsed: unknown = null;
    try {
      parsed = await res.json();
    } catch {
      // non-JSON error body
    }
    throw new ApiError(
      res.status,
      detailMessage(parsed, `Request failed (${res.status}).`),
    );
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  listSearches: () => request<SearchOut[]>("GET", "/api/searches"),
  getSearch: (id: number) => request<SearchOut>("GET", `/api/searches/${id}`),
  createSearch: (body: SearchIn) =>
    request<SearchOut>("POST", "/api/searches", body),
  updateSearch: (id: number, body: SearchIn) =>
    request<SearchOut>("PUT", `/api/searches/${id}`, body),
  deleteSearch: (id: number) =>
    request<void>("DELETE", `/api/searches/${id}`),
  geocode: (address: string) =>
    request<GeocodeOut>("POST", "/api/geocode", { address }),
  checkNow: (id: number) =>
    request<CheckOut>("POST", `/api/searches/${id}/check`),
  listListings: (id: number, tab: Tab) =>
    request<ListingsOut>("GET", `/api/searches/${id}/listings?tab=${tab}`),
  setListingStatus: (id: number, listingId: number, status: SettableStatus) =>
    request<ListingOut>(
      "POST",
      `/api/searches/${id}/listings/${listingId}/status`,
      { status },
    ),
  markAllSeen: (id: number) =>
    request<MarkSeenOut>("POST", `/api/searches/${id}/mark-all-seen`),
};

export const keys = {
  searches: ["searches"] as const,
  search: (id: number) => ["searches", id] as const,
  listings: (id: number, tab: Tab) => ["listings", id, tab] as const,
  listingsFor: (id: number) => ["listings", id] as const,
};

export const useSearches = () =>
  useQuery({ queryKey: keys.searches, queryFn: api.listSearches });

export const useSearch = (id: number) =>
  useQuery({ queryKey: keys.search(id), queryFn: () => api.getSearch(id) });

export function useCreateSearch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.createSearch,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.searches }),
  });
}

export function useUpdateSearch(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SearchIn) => api.updateSearch(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.searches });
      qc.invalidateQueries({ queryKey: keys.listingsFor(id) });
    },
  });
}

export function useDeleteSearch() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.deleteSearch,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.searches }),
  });
}

export const useGeocode = () => useMutation({ mutationFn: api.geocode });

export function useCheckNow(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.checkNow(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.searches }),
  });
}

export const useListings = (id: number, tab: Tab) =>
  useQuery({
    queryKey: keys.listings(id, tab),
    queryFn: () => api.listListings(id, tab),
  });

export function useSetListingStatus(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { listingId: number; status: SettableStatus }) =>
      api.setListingStatus(id, v.listingId, v.status),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.listingsFor(id) }),
  });
}

export function useMarkAllSeen(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.markAllSeen(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.listingsFor(id) }),
  });
}
