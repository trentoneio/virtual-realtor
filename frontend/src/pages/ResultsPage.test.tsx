import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defaultSearch } from "../components/criteria/defaults";
import type { ListingOut, SearchOut, Tab } from "../types";
import ResultsPage from "./ResultsPage";

vi.mock("../components/MapView", () => ({
  default: ({ listings }: { listings: ListingOut[] }) => (
    <div data-testid="map">{listings.map((l) => l.listing_id).join(",")}</div>
  ),
}));

function listing(id: number, status: string): ListingOut {
  return {
    listing_id: id,
    address: `${id} Main St`,
    price: 300000,
    payment: null,
    beds: 3,
    baths: 2,
    sqft: null,
    home_type: null,
    photo_url: null,
    url: null,
    lat: null,
    lon: null,
    score: 80,
    breakdown: [],
    notes: [],
    commutes: [],
    status,
    off_market: false,
    tags: status === "new" ? [{ kind: "new", amount: null }] : [],
  };
}

let master: ListingOut[];
let search: SearchOut;
let calls: string[];

function inTab(l: ListingOut, tab: Tab): boolean {
  if (tab === "new") return l.status === "new";
  if (tab === "all") return l.status !== "ruled_out";
  if (tab === "shortlist") return l.status === "favorited";
  return l.status === "ruled_out";
}

function json(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function fakeFetch(path: string, init?: RequestInit) {
  calls.push(`${init?.method ?? "GET"} ${path}`);
  const status = path.match(/listings\/(\d+)\/status/);
  if (status) {
    const l = master.find((m) => m.listing_id === Number(status[1]))!;
    l.status = JSON.parse(String(init?.body)).status;
    l.tags = l.status === "new" ? [{ kind: "new", amount: null }] : [];
    return Promise.resolve(json(l));
  }
  const tab = path.match(/tab=(\w+)/)?.[1] as Tab | undefined;
  if (tab) {
    const counts = Object.fromEntries(
      (["new", "all", "shortlist", "ruled_out"] as Tab[]).map((t) => [
        t,
        master.filter((m) => inTab(m, t)).length,
      ]),
    );
    const keep = (path.match(/keep=([\d,]+)/)?.[1] ?? "").split(",").map(Number);
    const shown = master.filter((m) => inTab(m, tab) || keep.includes(m.listing_id));
    const size = Number(path.match(/page_size=(\d+)/)?.[1] ?? 10);
    const last = Math.max(1, Math.ceil(shown.length / size));
    const page = Math.min(Number(path.match(/[?&]page=(\d+)/)?.[1] ?? 1), last);
    return Promise.resolve(
      json({
        counts,
        listings: shown
          .slice((page - 1) * size, page * size)
          .map((m) => ({ ...m })),
        page,
        page_size: size,
        total: shown.length,
      }),
    );
  }
  if (path.endsWith("/check")) return Promise.resolve(json({ job_id: 1 }));
  return Promise.resolve(json(search));
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/searches/1"]}>
        <Routes>
          <Route path="/searches/:id" element={<ResultsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  calls = [];
  master = [listing(1, "new"), listing(2, "seen")];
  search = {
    ...defaultSearch(),
    id: 1,
    last_quick_at: null,
    last_sweep_at: null,
    next_check_at: "2030-01-01T00:00:00Z",
    last_error: null,
    last_warning: null,
    check_running: false,
  } as SearchOut;
  vi.stubGlobal("fetch", vi.fn(fakeFetch));
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

describe("ResultsPage", () => {
  it("keeps an opened new card visible, now seen, with updated counts", async () => {
    renderPage();
    fireEvent.click(await screen.findByText("1 Main St"));
    await waitFor(() => expect(screen.getByRole("tab", { name: "New (0)" })).toBeInTheDocument());
    expect(screen.getByText("1 Main St")).toBeInTheDocument();
    expect(screen.queryByText("NEW")).toBeNull();
    // Opened card still shows its actions.
    expect(screen.getByText("✕ Rule out")).toBeInTheDocument();
  });

  it("keeps a ruled-out card visible on All and offers Restore", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: /All matches/ }));
    fireEvent.click(await screen.findByText("2 Main St"));
    fireEvent.click(await screen.findByText("✕ Rule out"));
    expect(await screen.findByText("↺ Restore")).toBeInTheDocument();
    expect(screen.getByText("2 Main St")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Ruled out (1)" })).toBeInTheDocument(),
    );
  });

  it("shows per-tab empty states when switching tabs", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: /Shortlist/ }));
    expect(await screen.findByText("Your shortlist is empty")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /Ruled out/ }));
    expect(await screen.findByText("Nothing ruled out")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /^New/ }));
    expect(await screen.findByText("1 Main St")).toBeInTheDocument();
  });

  it("shows the backend's check error as is", async () => {
    search.last_error = "Last check failed: timed out";
    renderPage();
    expect(await screen.findByText("Last check failed: timed out")).toBeInTheDocument();
  });

  it("shows an incomplete-sweep warning as a muted note", async () => {
    search.last_warning =
      "Some areas returned incomplete results: Boise, ID (no homes returned)";
    renderPage();
    const note = await screen.findByText(
      "⚠ Some areas returned incomplete results: Boise, ID (no homes returned)",
    );
    expect(note).toHaveClass("muted");
    expect(note).not.toHaveClass("error");
    expect(note).not.toHaveClass("warn");
  });

  it("shows the new-tab empty state", async () => {
    master = [listing(2, "seen")];
    renderPage();
    expect(
      await screen.findByText("No new homes since your last visit"),
    ).toBeInTheDocument();
  });

  it("refetches listings when a running check finishes", async () => {
    search.check_running = true;
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      renderPage();
      await screen.findByText("Checking…");
      const before = calls.filter((c) => c.includes("tab=new")).length;
      search.check_running = false;
      await vi.advanceTimersByTimeAsync(10_500);
      await waitFor(() =>
        expect(calls.filter((c) => c.includes("tab=new")).length).toBeGreaterThan(before),
      );
      expect(await screen.findByText("Check now")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("starts polling right after Check now", async () => {
    renderPage();
    fireEvent.click(await screen.findByText("Check now"));
    expect(await screen.findByText("Checking…")).toBeInTheDocument();
    // The server has not reported running yet; the UI must not flip back.
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.getByText("Checking…")).toBeInTheDocument();
  });

  describe("paging", () => {
    const ids = (from: number, to: number) =>
      Array.from({ length: to - from + 1 }, (_, i) => String(from + i)).join(",");

    beforeEach(() => {
      master = Array.from({ length: 25 }, (_, i) => listing(i + 1, "new"));
    });

    it("shows ten homes per page with Prev and Next", async () => {
      renderPage();
      expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
      expect(screen.getByTestId("map")).toHaveTextContent(ids(1, 10));
      expect(screen.getByRole("button", { name: "Prev" })).toBeDisabled();

      fireEvent.click(screen.getByRole("button", { name: "Next" }));
      expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
      expect(await screen.findByText("11 Main St")).toBeInTheDocument();
      expect(screen.queryByText("1 Main St")).toBeNull();
      // The map shows the current page's homes only.
      expect(screen.getByTestId("map")).toHaveTextContent(ids(11, 20));
      expect(calls).toContain("GET /api/searches/1/listings?tab=new&page=2&page_size=10");

      fireEvent.click(screen.getByRole("button", { name: "Next" }));
      expect(await screen.findByText("Page 3 of 3")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
      fireEvent.click(screen.getByRole("button", { name: "Prev" }));
      expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
    });

    it("resets to page 1 when switching tabs", async () => {
      renderPage();
      fireEvent.click(await screen.findByRole("button", { name: "Next" }));
      expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("tab", { name: /All matches/ }));
      expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
      expect(calls).toContain("GET /api/searches/1/listings?tab=all&page=1&page_size=10");
      fireEvent.click(screen.getByRole("tab", { name: /^New/ }));
      expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
      expect(await screen.findByText("1 Main St")).toBeInTheDocument();
    });

    it("keeps the page when a card is opened and marked seen", async () => {
      renderPage();
      fireEvent.click(await screen.findByRole("button", { name: "Next" }));
      fireEvent.click(await screen.findByText("12 Main St"));
      await waitFor(() =>
        expect(screen.getByRole("tab", { name: "New (24)" })).toBeInTheDocument(),
      );
      expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
      expect(screen.getByText("12 Main St")).toBeInTheDocument();
      expect(screen.getByText("11 Main St")).toBeInTheDocument();
      expect(screen.getByText("✕ Rule out")).toBeInTheDocument();
    });

    it("does not skip homes after opening new cards", async () => {
      renderPage();
      fireEvent.click(await screen.findByText("1 Main St"));
      await waitFor(() =>
        expect(screen.getByRole("tab", { name: "New (24)" })).toBeInTheDocument(),
      );
      fireEvent.click(await screen.findByText("2 Main St"));
      await waitFor(() =>
        expect(screen.getByRole("tab", { name: "New (23)" })).toBeInTheDocument(),
      );
      fireEvent.click(screen.getByRole("button", { name: "Next" }));
      expect(await screen.findByText("11 Main St")).toBeInTheDocument();
      expect(screen.getByTestId("map")).toHaveTextContent(ids(11, 20));
      expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
      expect(calls).toContain(
        "GET /api/searches/1/listings?tab=new&page=2&page_size=10&keep=1,2",
      );

      // A tab switch forgets the kept homes.
      fireEvent.click(screen.getByRole("tab", { name: /All matches/ }));
      await screen.findByText("Page 1 of 3");
      expect(calls).toContain("GET /api/searches/1/listings?tab=all&page=1&page_size=10");
    });

    it("keeps the page count while the next page loads", async () => {
      let release: () => void = () => {};
      const gate = new Promise<void>((r) => (release = r));
      vi.stubGlobal(
        "fetch",
        vi.fn(async (path: string, init?: RequestInit) => {
          if (path.includes("page=2&")) await gate;
          return fakeFetch(path, init);
        }),
      );
      renderPage();
      fireEvent.click(await screen.findByRole("button", { name: "Next" }));
      // Loading: the pager stays, with the known page count.
      expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Prev" })).toBeEnabled();
      release();
      expect(await screen.findByText("11 Main St")).toBeInTheDocument();
      expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
    });

    it("starts fresh when another search is opened", async () => {
      function GoToSearch2() {
        const navigate = useNavigate();
        return <button onClick={() => navigate("/searches/2")}>other search</button>;
      }
      const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={["/searches/1"]}>
            <GoToSearch2 />
            <Routes>
              <Route path="/searches/:id" element={<ResultsPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>,
      );
      fireEvent.click(await screen.findByRole("tab", { name: /All matches/ }));
      fireEvent.click(await screen.findByRole("button", { name: "Next" }));
      fireEvent.click(await screen.findByText("12 Main St"));
      fireEvent.click(await screen.findByText("✕ Rule out"));
      await screen.findByText("↺ Restore");

      fireEvent.click(screen.getByText("other search"));

      expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
      expect(screen.getByRole("tab", { name: /^New/ })).toHaveAttribute(
        "aria-selected",
        "true",
      );
      expect(calls).toContain(
        "GET /api/searches/2/listings?tab=new&page=1&page_size=10",
      );
      expect(calls.filter((c) => c.startsWith("GET /api/searches/2/listings"))).toEqual([
        "GET /api/searches/2/listings?tab=new&page=1&page_size=10",
      ]);
    });

    it("hides the pager when everything fits on one page", async () => {
      master = [listing(1, "new")];
      renderPage();
      expect(await screen.findByText("1 Main St")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Next" })).toBeNull();
    });
  });
});
