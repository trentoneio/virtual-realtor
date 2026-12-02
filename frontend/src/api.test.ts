import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, keys, useUpdateSearch } from "./api";
import type { SearchIn, SearchOut } from "./types";

function stubFetch(res: Response | Error) {
  const fn = vi.fn(async () => {
    if (res instanceof Error) throw res;
    return res;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

function json(body: unknown, status: number) {
  return new Response(JSON.stringify(body), { status });
}

async function failure(): Promise<ApiError> {
  try {
    await api.getSearch(1);
  } catch (e) {
    return e as ApiError;
  }
  throw new Error("expected request to fail");
}

afterEach(() => vi.unstubAllGlobals());

describe("api errors", () => {
  it("explains a rate-limit page that has no JSON detail", async () => {
    stubFetch(new Response("<html>429 Too Many Requests</html>", { status: 429 }));
    const err = await failure();
    expect(err.status).toBe(429);
    expect(err.message).toBe("Too many attempts. Wait a minute and try again.");
  });

  it("uses a string detail as the message", async () => {
    stubFetch(json({ detail: "Search not found." }, 404));
    const err = await failure();
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toBe("Search not found.");
    expect(err.status).toBe(404);
  });

  it("reads a coded detail's code and message", async () => {
    stubFetch(
      json({ detail: { code: "check_running", message: "Busy, try later." } }, 409),
    );
    const err = await failure();
    expect(err.status).toBe(409);
    expect(err.code).toBe("check_running");
    expect(err.message).toBe("Busy, try later.");
  });

  it("includes the field path in FastAPI 422 messages", async () => {
    stubFetch(
      json(
        {
          detail: [
            {
              loc: ["body", "criteria", "price", "still_ok"],
              msg: "Value error, still_ok is required unless mode is ignore",
              type: "value_error",
            },
            { loc: ["body", "name"], msg: "String too short", type: "x" },
          ],
        },
        422,
      ),
    );
    const err = await failure();
    expect(err.status).toBe(422);
    expect(err.fieldErrors).toEqual([
      {
        path: "criteria.price.still_ok",
        message: "Value error, still_ok is required unless mode is ignore",
      },
      { path: "name", message: "String too short" },
    ]);
    expect(err.message).toBe(
      "criteria.price.still_ok: Value error, still_ok is required unless mode is ignore; name: String too short",
    );
  });

  it("falls back when the body is not JSON", async () => {
    stubFetch(new Response("<html>bad gateway</html>", { status: 502 }));
    const err = await failure();
    expect(err.message).toBe("Request failed (502).");
    expect(err.status).toBe(502);
    expect(err.fieldErrors).toEqual([]);
  });

  it("reports network failures with status 0", async () => {
    stubFetch(new TypeError("Failed to fetch"));
    const err = await failure();
    expect(err.status).toBe(0);
    expect(err.message).toMatch(/Couldn't reach the server/);
  });
});

describe("useUpdateSearch", () => {
  it("caches the saved search so a queued rescore starts polling", async () => {
    const qc = new QueryClient();
    const before = { id: 3, name: "A", check_running: false } as SearchOut;
    qc.setQueryData(keys.search(3), before);
    stubFetch(json({ ...before, check_running: true }, 200));
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: qc }, children);
    const { result } = renderHook(() => useUpdateSearch(3), { wrapper });

    await act(() => result.current.mutateAsync({ name: "A" } as SearchIn));

    expect(qc.getQueryData<SearchOut>(keys.search(3))?.check_running).toBe(true);
  });
});
