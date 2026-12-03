import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { defaultSearch } from "../components/criteria/defaults";
import type { SearchOut } from "../types";
import CriteriaPage from "./CriteriaPage";

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={["/searches/new"]}>
        <Routes>
          <Route path="/searches/new" element={<CriteriaPage />} />
          <Route path="/searches/:id" element={<p>Results page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("CriteriaPage", () => {
  it("says year built means built in or after the year entered", () => {
    renderPage();
    expect(screen.queryByText(/built in or after/i)).toBeNull();
    fireEvent.change(screen.getByLabelText("Year built mode"), {
      target: { value: "dealbreaker" },
    });
    expect(
      screen.getByText(
        "Homes built in or after this year pass; older homes are dropped.",
      ),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Year built mode"), {
      target: { value: "preference" },
    });
    expect(
      screen.getByText(
        "Newer is better. Built in or after the ideal year earns full points, falling to none at the still OK year.",
      ),
    ).toBeInTheDocument();
  });

  it("blocks Save until there is a name and a location", () => {
    renderPage();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Search name"), {
      target: { value: "Home" },
    });
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Location 1"), {
      target: { value: "Boise, ID" },
    });
    expect(save).toBeEnabled();
  });

  it("shows a 422 field error next to its control", async () => {
    mockFetch(422, {
      detail: [
        {
          loc: ["body", "criteria", "beds"],
          msg: "still_ok is required unless mode is ignore",
        },
      ],
    });
    renderPage();
    fireEvent.change(screen.getByLabelText("Search name"), {
      target: { value: "Home" },
    });
    fireEvent.change(screen.getByLabelText("Location 1"), {
      target: { value: "Boise, ID" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText("still_ok is required unless mode is ignore"),
    ).toBeInTheDocument();
    // Fully matched inline, so no summary banner repeats it.
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("lists unmatched 422 errors in the summary", async () => {
    mockFetch(422, {
      detail: [
        { loc: ["body", "criteria"], msg: "commute labels must be unique" },
      ],
    });
    renderPage();
    fireEvent.change(screen.getByLabelText("Search name"), {
      target: { value: "Home" },
    });
    fireEvent.change(screen.getByLabelText("Location 1"), {
      target: { value: "Boise, ID" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "commute labels must be unique",
    );
  });

  it("saves and navigates to the results", async () => {
    const fn = mockFetch(201, { id: 7 });
    renderPage();
    fireEvent.change(screen.getByLabelText("Search name"), {
      target: { value: "Home" },
    });
    fireEvent.change(screen.getByLabelText("Location 1"), {
      target: { value: "Boise, ID" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Results page")).toBeInTheDocument();
    const [url, init] = fn.mock.calls[0];
    expect(url).toBe("/api/searches");
    expect(JSON.parse(init.body).criteria.locations).toEqual(["Boise, ID"]);
  });
});

describe("CriteriaPage edit mode", () => {
  it("round-trips an existing search when only the name changes", async () => {
    const base = defaultSearch();
    const existing: SearchOut = {
      ...base,
      id: 5,
      name: "Old name",
      ntfy_topic: "homes",
      email_to: "me@example.com",
      price_drop_threshold: 5000,
      criteria: {
        ...base.criteria,
        locations: ["Boise, ID", "Boise, ID"],
        stories: {
          mode: "preference",
          importance: 2,
          ideal: 2,
          still_ok: 1,
          direction: "higher",
        },
        keywords: [{ keyword: "basement", mode: "preference", importance: 4 }],
        commutes: [
          {
            label: "Office",
            address: "1 Main St",
            lat: 43.6,
            lon: -116.2,
            travel_mode: "cycle",
            arrival_time: "08:30:00",
            criterion: {
              mode: "dealbreaker",
              importance: 3,
              ideal: null,
              still_ok: 30,
              direction: "lower",
            },
          },
        ],
      },
      last_quick_at: null,
      last_sweep_at: null,
      next_check_at: "2026-12-01T00:00:00Z",
      last_error: null,
      last_warning: null,
      check_running: false,
    };
    const fn = vi.fn((_url: string, _init?: RequestInit) =>
      Promise.resolve(
        new Response(JSON.stringify(existing), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    vi.stubGlobal("fetch", fn);
    const qc = new QueryClient({
      defaultOptions: { mutations: { retry: false }, queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/searches/5/edit"]}>
          <Routes>
            <Route path="/searches/:id/edit" element={<CriteriaPage />} />
            <Route path="/searches/:id" element={<p>Results page</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const name = await screen.findByLabelText("Search name");
    expect(name).toHaveValue("Old name");
    fireEvent.change(name, { target: { value: "New name" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Results page")).toBeInTheDocument();

    const put = fn.mock.calls.find(([, init]) => init?.method === "PUT")!;
    expect(put[0]).toBe("/api/searches/5");
    const sent = JSON.parse(put[1]!.body as string);
    const expected: Record<string, unknown> = { ...existing };
    for (const k of [
      "id",
      "last_quick_at",
      "last_sweep_at",
      "next_check_at",
      "last_error",
      "last_warning",
      "check_running",
    ]) {
      delete expected[k];
    }
    expect(sent).toEqual({ ...expected, name: "New name" });
  });
});

describe("CriteriaPage while a check runs", () => {
  const BUSY =
    "A check is running for this search. Try again when it finishes.";

  function existing(check_running: boolean): SearchOut {
    return {
      ...defaultSearch(),
      id: 5,
      name: "Home",
      criteria: { ...defaultSearch().criteria, locations: ["Boise, ID"] },
      last_quick_at: null,
      last_sweep_at: "2026-12-01T00:00:00Z",
      next_check_at: "2026-12-01T04:00:00Z",
      last_error: null,
      last_warning: null,
      check_running,
    };
  }

  function renderEdit(search: SearchOut, putStatus = 200, putBody: unknown = search) {
    const fn = vi.fn((_url: string, init?: RequestInit) => {
      const put = init?.method === "PUT";
      return Promise.resolve(
        new Response(JSON.stringify(put ? putBody : search), {
          status: put ? putStatus : 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });
    vi.stubGlobal("fetch", fn);
    const qc = new QueryClient({
      defaultOptions: { mutations: { retry: false }, queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={["/searches/5/edit"]}>
          <Routes>
            <Route path="/searches/:id/edit" element={<CriteriaPage />} />
            <Route path="/searches/:id" element={<p>Results page</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    return fn;
  }

  it("disables Save with a hint when locations change during a check", async () => {
    renderEdit(existing(true));
    const loc = await screen.findByLabelText("Location 1");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeEnabled(); // other edits stay allowed
    fireEvent.change(loc, { target: { value: "Meridian, ID" } });
    expect(save).toBeDisabled();
    expect(
      screen.getByText(
        "A check is running — change the locations when it finishes.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the API's busy message in the search area", async () => {
    renderEdit(existing(false), 409, {
      detail: { code: "check_running", message: BUSY },
    });
    const loc = await screen.findByLabelText("Location 1");
    fireEvent.change(loc, { target: { value: "Meridian, ID" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const msg = await screen.findByText(BUSY);
    expect(msg).toHaveClass("field-error");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps other conflicts in the summary banner", async () => {
    const taken = "A check is running out of names."; // text must not matter
    renderEdit(existing(false), 409, {
      detail: { code: "duplicate_name", message: taken },
    });
    const loc = await screen.findByLabelText("Location 1");
    fireEvent.change(loc, { target: { value: "Meridian, ID" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(taken);
  });
});
