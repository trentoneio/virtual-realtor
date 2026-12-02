import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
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
