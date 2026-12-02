import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import CommuteEditor from "./CommuteEditor";
import type { Commute } from "../types";

function Harness({
  initial = [],
  onValidity,
}: {
  initial?: Commute[];
  onValidity: (v: boolean) => void;
}) {
  const [value, setValue] = useState<Commute[]>(initial);
  return (
    <>
      <CommuteEditor
        value={value}
        onChange={setValue}
        onValidityChange={onValidity}
      />
      <button
        onClick={() =>
          setValue((v) => v.map((c) => ({ ...c, address: "Elsewhere" })))
        }
      >
        Change address externally
      </button>
      <pre data-testid="value">{JSON.stringify(value)}</pre>
    </>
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

const saved: Commute = {
  label: "Office",
  address: "1 Main St",
  lat: 43.6,
  lon: -116.2,
  travel_mode: "drive",
  arrival_time: null,
  criterion: {
    mode: "ignore",
    importance: 3,
    ideal: null,
    still_ok: null,
    direction: "lower",
  },
};

afterEach(() => vi.unstubAllGlobals());

describe("CommuteEditor", () => {
  it("is invalid until the address is matched", async () => {
    mockFetch(200, { lat: 43.61, lon: -116.2, label: "Boise, ID, USA" });
    const onValidity = vi.fn();
    render(<Harness onValidity={onValidity} />);

    fireEvent.click(screen.getByRole("button", { name: "Add commute" }));
    expect(onValidity).toHaveBeenLastCalledWith(false);

    fireEvent.change(screen.getByLabelText("Commute 1 address"), {
      target: { value: "Boise" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));

    expect(await screen.findByText("Matched: Boise, ID, USA")).toBeInTheDocument();
    await waitFor(() => expect(onValidity).toHaveBeenLastCalledWith(true));
    expect(screen.getByTestId("value").textContent).toContain("43.61");
  });

  it("ignores a lookup result if the address changed meanwhile", async () => {
    let resolve!: (r: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockReturnValue(new Promise<Response>((r) => (resolve = r))),
    );
    const onValidity = vi.fn();
    render(<Harness onValidity={onValidity} />);
    fireEvent.click(screen.getByRole("button", { name: "Add commute" }));
    fireEvent.change(screen.getByLabelText("Commute 1 address"), {
      target: { value: "Boise" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));

    // While busy the row is locked.
    expect(screen.getByLabelText("Commute 1 address")).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Remove commute 1" }),
    ).toBeDisabled();

    fireEvent.click(
      screen.getByRole("button", { name: "Change address externally" }),
    );
    resolve(
      new Response(
        JSON.stringify({ lat: 43.61, lon: -116.2, label: "Boise, ID, USA" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Find" })).toBeEnabled(),
    );
    expect(screen.queryByText(/Matched:/)).toBeNull();
    expect(screen.getByTestId("value").textContent).not.toContain("43.61");
    expect(onValidity).toHaveBeenLastCalledWith(false);
  });

  it("clears the match when the address is edited", () => {
    const onValidity = vi.fn();
    render(<Harness initial={[saved]} onValidity={onValidity} />);
    expect(onValidity).toHaveBeenLastCalledWith(true);

    fireEvent.change(screen.getByLabelText("Commute 1 address"), {
      target: { value: "2 Other St" },
    });
    expect(onValidity).toHaveBeenLastCalledWith(false);
  });

  it("shows the API message when the address is not found", async () => {
    mockFetch(404, { detail: "Address not found" });
    render(<Harness onValidity={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Add commute" }));
    fireEvent.change(screen.getByLabelText("Commute 1 address"), {
      target: { value: "nowhere" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Find" }));
    expect(await screen.findByText("Address not found")).toBeInTheDocument();
  });

  it("removes a commute and reports validity again", () => {
    const onValidity = vi.fn();
    render(<Harness initial={[saved]} onValidity={onValidity} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove commute 1" }));
    expect(screen.queryByLabelText("Commute 1 address")).toBeNull();
    expect(onValidity).toHaveBeenLastCalledWith(true);
  });
});
