import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type {
  AuthStatus,
  CheckOut,
  GeocodeOut,
  ListingOut,
  ListingsOut,
  LoginIn,
  MarkSeenOut,
  SearchIn,
  SearchOut,
  SettableStatus,
  SetupIn,
  Tab,
} from "./types";

export interface FieldError {
  path: string; // e.g. "criteria.price.still_ok"
  message: string;
}

export class ApiError extends Error {
  status: number;
  fieldErrors: FieldError[];
  // Machine-readable reason, e.g. "check_running" or "duplicate_name".
  code: string | null;
  constructor(
    status: number,
    message: string,
    fieldErrors: FieldError[] = [],
    code: string | null = null,
  ) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
    this.code = code;
  }
}

/** Parse a FastAPI error body (`detail`) into a message and field errors. */
function parseError(
  body: unknown,
  fallback: string,
): { message: string; fieldErrors: FieldError[]; code: string | null } {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") {
    return { message: detail, fieldErrors: [], code: null };
  }
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const { code, message } = detail as { code?: unknown; message?: unknown };
    if (typeof message === "string") {
      return {
        message,
        fieldErrors: [],
        code: typeof code === "string" ? code : null,
      };
    }
  }
  if (Array.isArray(detail)) {
    const fieldErrors: FieldError[] = [];
    for (const d of detail) {
      const { loc, msg } = (d ?? {}) as { loc?: unknown; msg?: unknown };
      if (typeof msg !== "string") continue;
      const path = Array.isArray(loc) ? loc.slice(1).join(".") : "";
      fieldErrors.push({ path, message: msg });
    }
    if (fieldErrors.length) {
      const message = fieldErrors
        .map((f) => (f.path ? `${f.path}: ${f.message}` : f.message))
        .join("; ");
      return { message, fieldErrors, code: null };
    }
  }
  return { message: fallback, fieldErrors: [], code: null };
}

// Called when the API says the session is missing or gone (401), except
// for the sign-in and setup calls themselves. Set by AuthGate.
let unauthorizedHandler: (() => void) | null = null;

export function onUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  let res: Response;
  // The custom header is part of the API's CSRF check.
  const headers: Record<string, string> = { "X-Requested-With": "XMLHttpRequest" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    res = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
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
    const { message, fieldErrors, code } = parseError(
      parsed,
      res.status === 429
        ? "Too many attempts. Wait a minute and try again."
        : `Request failed (${res.status}).`,
    );
    if (res.status === 401 && !path.startsWith("/api/auth/")) {
      unauthorizedHandler?.();
    }
    throw new ApiError(res.status, message, fieldErrors, code);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const PAGE_SIZE = 10;

export const api = {
  authStatus: () => request<AuthStatus>("GET", "/api/auth/status"),
  setup: (body: SetupIn) => request<{ username: string }>("POST", "/api/auth/setup", body),
  login: (body: LoginIn) => request<{ username: string }>("POST", "/api/auth/login", body),
  logout: () => request<{ ok: true }>("POST", "/api/auth/logout"),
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
  listListings: (id: number, tab: Tab, page = 1, keep: number[] = []) =>
    request<ListingsOut>(
      "GET",
      `/api/searches/${id}/listings?tab=${tab}&page=${page}&page_size=${PAGE_SIZE}` +
        (keep.length ? `&keep=${keep.join(",")}` : ""),
    ),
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
  listings: (id: number, tab: Tab, page: number) =>
    ["listings", id, tab, page] as const,
  listingsFor: (id: number) => ["listings", id] as const,
};

export const useSearches = () =>
  useQuery({ queryKey: keys.searches, queryFn: api.listSearches });

export const useSearch = (id: number) =>
  useQuery({
    queryKey: keys.search(id),
    queryFn: () => api.getSearch(id),
    // Poll status while a check runs.
    refetchInterval: (q) => (q.state.data?.check_running ? 10_000 : false),
  });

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
    onSuccess: (saved) => {
      // The response reports the queued rescore/sweep as check_running, so
      // the results page polls and reloads listings once it finishes.
      qc.setQueryData(keys.search(id), saved);
      qc.invalidateQueries({ queryKey: keys.searches, exact: true });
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
    // Show "Checking…" and start polling at once, without waiting for the
    // next status fetch.
    onSuccess: () =>
      qc.setQueryData<SearchOut>(keys.search(id), (old) =>
        old && { ...old, check_running: true },
      ),
  });
}

/**
 * `keep`: homes whose status changed on this tab; the API keeps them in
 * the list so pages do not shift. It is left out of the key on purpose:
 * adding an id must not refetch (and reshuffle) the page on screen.
 */
export const useListings = (
  id: number,
  tab: Tab,
  page: number,
  keep: number[] = [],
) =>
  useQuery({
    queryKey: keys.listings(id, tab, page),
    queryFn: () => api.listListings(id, tab, page, keep),
  });

function inTab(l: ListingOut, tab: Tab): boolean {
  if (tab === "new") return l.status === "new";
  if (tab === "all") return l.status !== "ruled_out" && !l.off_market;
  if (tab === "shortlist") return l.status === "favorited";
  return l.status === "ruled_out";
}

const TAB_NAMES: Tab[] = ["new", "all", "shortlist", "ruled_out"];

/**
 * Patch the changed listing into the current page's cache so the card stays
 * put (in its new state, on the same page) until the user switches tabs or
 * pages; every other tab and page is refetched. Tab counts are adjusted
 * locally.
 */
export function useSetListingStatus(id: number, tab: Tab, page: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { listingId: number; status: SettableStatus }) =>
      api.setListingStatus(id, v.listingId, v.status),
    onSuccess: (updated) => {
      qc.setQueryData<ListingsOut>(keys.listings(id, tab, page), (old) => {
        if (!old) return old;
        const prev = old.listings.find((l) => l.listing_id === updated.listing_id);
        const counts = { ...old.counts };
        if (prev) {
          for (const t of TAB_NAMES) {
            counts[t] += Number(inTab(updated, t)) - Number(inTab(prev, t));
          }
        }
        return {
          ...old,
          counts,
          // The changed home stays in this tab's list (see `keep`).
          listings: old.listings.map((l) =>
            l.listing_id === updated.listing_id ? updated : l,
          ),
        };
      });
      qc.invalidateQueries({
        queryKey: keys.listingsFor(id),
        predicate: (q) => q.queryKey[2] !== tab || q.queryKey[3] !== page,
      });
    },
  });
}

export function useMarkAllSeen(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.markAllSeen(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.listingsFor(id) }),
  });
}
