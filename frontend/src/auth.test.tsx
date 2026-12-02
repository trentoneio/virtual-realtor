import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { AuthGate, SignOutButton } from "./auth";
import type { AuthStatus } from "./types";

type Handler = (init: RequestInit) => { status: number; body: unknown };

/** Fake fetch routed by "METHOD path"; records every call. */
function server(routes: Record<string, Handler>) {
  const calls: { key: string; init: RequestInit }[] = [];
  const fn = vi.fn(async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, init });
    const handler = routes[key];
    if (!handler) throw new Error(`unexpected request ${key}`);
    const { status, body } = handler(init);
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return calls;
}

const status = (over: Partial<AuthStatus>): Handler => () => ({
  status: 200,
  body: {
    enabled: true,
    setup_required: false,
    authenticated: false,
    username: null,
    ...over,
  },
});

function Searches() {
  const q = useQuery({ queryKey: ["searches"], queryFn: api.listSearches });
  return <p>{q.isSuccess ? "The app" : "loading app"}</p>;
}

function renderGate() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={qc}>
      <SignOutButton />
      <AuthGate>
        <Searches />
      </AuthGate>
    </QueryClientProvider>,
  );
  return qc;
}

function type(label: string | RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

afterEach(() => vi.unstubAllGlobals());

describe("api requests", () => {
  it("send X-Requested-With on every call", async () => {
    const calls = server({
      "GET /api/searches": () => ({ status: 200, body: [] }),
      "POST /api/searches/1/check": () => ({ status: 200, body: {} }),
    });
    await api.listSearches();
    await api.checkNow(1);
    for (const c of calls) {
      expect(new Headers(c.init.headers).get("X-Requested-With")).toBe(
        "XMLHttpRequest",
      );
    }
  });
});

describe("AuthGate", () => {
  it("shows the app straight away when login is off", async () => {
    server({
      "GET /api/auth/status": status({ enabled: false, authenticated: true }),
      "GET /api/searches": () => ({ status: 200, body: [] }),
    });
    renderGate();
    expect(await screen.findByText("The app")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("explains when the domain is used while login is off", async () => {
    server({
      "GET /api/auth/status": () => ({
        status: 403,
        body: {
          detail: "Login is off. Set AUTH_ENABLED=true before using the domain.",
        },
      }),
    });
    renderGate();
    expect(
      await screen.findByText(
        "Login is off. Set AUTH_ENABLED=true before using the domain.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("The app")).toBeNull();
  });

  it("asks to create the login, with a hint where the code is", async () => {
    let created = false;
    const calls = server({
      "GET /api/auth/status": () =>
        status(
          created
            ? { authenticated: true, username: "household" }
            : { setup_required: true },
        )({}),
      "POST /api/auth/setup": () => {
        created = true;
        return { status: 200, body: { username: "household" } };
      },
      "GET /api/searches": () => ({ status: 200, body: [] }),
    });
    renderGate();
    expect(
      await screen.findByRole("heading", { name: "Create your login" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/docker logs realtor-api/)).toBeInTheDocument();
    type("Username", "household");
    type("Password", "correct horse battery");
    type("Confirm password", "correct horse battery");
    type("Setup code", "ABCD-EFGH");
    fireEvent.click(screen.getByRole("button", { name: "Create login" }));
    expect(await screen.findByText("The app")).toBeInTheDocument();
    const setup = calls.find((c) => c.key === "POST /api/auth/setup")!;
    expect(JSON.parse(String(setup.init.body))).toEqual({
      username: "household",
      password: "correct horse battery",
      confirm: "correct horse battery",
      code: "ABCD-EFGH",
    });
  });

  it("checks password length and match before sending", async () => {
    const calls = server({
      "GET /api/auth/status": status({ setup_required: true }),
    });
    renderGate();
    await screen.findByRole("heading", { name: "Create your login" });
    type("Username", "household");
    type("Password", "too short");
    type("Confirm password", "too short");
    type("Setup code", "ABCD-EFGH");
    fireEvent.click(screen.getByRole("button", { name: "Create login" }));
    expect(await screen.findByText(/at least 12 characters/)).toBeInTheDocument();
    type("Password", "correct horse battery");
    type("Confirm password", "correct horse batterx");
    fireEvent.click(screen.getByRole("button", { name: "Create login" }));
    expect(await screen.findByText(/don't match/)).toBeInTheDocument();
    expect(calls.some((c) => c.key === "POST /api/auth/setup")).toBe(false);
  });

  it("shows the server's message for a wrong setup code", async () => {
    server({
      "GET /api/auth/status": status({ setup_required: true }),
      "POST /api/auth/setup": () => ({
        status: 403,
        body: { detail: "That setup code is wrong." },
      }),
    });
    renderGate();
    await screen.findByRole("heading", { name: "Create your login" });
    type("Username", "household");
    type("Password", "correct horse battery");
    type("Confirm password", "correct horse battery");
    type("Setup code", "AAAA-AAAA");
    fireEvent.click(screen.getByRole("button", { name: "Create login" }));
    expect(
      await screen.findByText("That setup code is wrong."),
    ).toBeInTheDocument();
  });

  it("signs in and then shows the app with a Sign out button", async () => {
    let signedIn = false;
    const calls = server({
      "GET /api/auth/status": () =>
        status(signedIn ? { authenticated: true, username: "household" } : {})({}),
      "POST /api/auth/login": () => {
        signedIn = true;
        return { status: 200, body: { username: "household" } };
      },
      "GET /api/searches": () => ({ status: 200, body: [] }),
    });
    renderGate();
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    type("Username", "household");
    type("Password", "correct horse battery");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("The app")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    const login = calls.find((c) => c.key === "POST /api/auth/login")!;
    expect(JSON.parse(String(login.init.body))).toEqual({
      username: "household",
      password: "correct horse battery",
    });
  });

  it("shows wrong-password and lockout messages from the API", async () => {
    let attempt = 0;
    server({
      "GET /api/auth/status": status({}),
      "POST /api/auth/login": () =>
        ++attempt === 1
          ? { status: 401, body: { detail: "Wrong username or password." } }
          : {
              status: 429,
              body: {
                detail:
                  "Too many failed attempts. Sign-in is locked for 15 minutes from this address.",
              },
            },
    });
    renderGate();
    await screen.findByRole("heading", { name: "Sign in" });
    type("Username", "household");
    type("Password", "nope nope nope");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByText("Wrong username or password."),
    ).toBeInTheDocument();
    // A failed sign-in must not bounce the page or clear the form.
    expect(screen.getByLabelText("Username")).toHaveValue("household");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/locked for 15 minutes/)).toBeInTheDocument();
  });

  it("goes back to sign-in when the API answers 401", async () => {
    let sessionAlive = true;
    server({
      "GET /api/auth/status": () =>
        status(
          sessionAlive ? { authenticated: true, username: "household" } : {},
        )({}),
      "GET /api/searches": () => {
        sessionAlive = false; // e.g. user.json was deleted on the Pi
        return { status: 401, body: { detail: "Sign in to continue." } };
      },
    });
    const qc = renderGate();
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(qc.getQueryData(["searches"])).toBeUndefined(),
    );
  });

  it("signs out and clears cached data", async () => {
    let signedIn = true;
    const calls = server({
      "GET /api/auth/status": () =>
        status(signedIn ? { authenticated: true, username: "household" } : {})({}),
      "POST /api/auth/logout": () => {
        signedIn = false;
        return { status: 200, body: { ok: true } };
      },
      "GET /api/searches": () => ({ status: 200, body: [{ id: 1 }] }),
    });
    const qc = renderGate();
    await screen.findByText("The app");
    expect(qc.getQueryData(["searches"])).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(
      await screen.findByRole("heading", { name: "Sign in" }),
    ).toBeInTheDocument();
    expect(qc.getQueryData(["searches"])).toBeUndefined();
    const logout = calls.find((c) => c.key === "POST /api/auth/logout")!;
    expect(new Headers(logout.init.headers).get("X-Requested-With")).toBe(
      "XMLHttpRequest",
    );
  });
});
