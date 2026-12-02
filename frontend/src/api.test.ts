import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";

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
  it("uses a string detail as the message", async () => {
    stubFetch(json({ detail: "Search not found." }, 404));
    const err = await failure();
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toBe("Search not found.");
    expect(err.status).toBe(404);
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
