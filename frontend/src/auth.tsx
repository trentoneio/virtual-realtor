import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  type FormEvent,
  type InputHTMLAttributes,
  type ReactNode,
  useEffect,
  useState,
} from "react";
import { api, onUnauthorized } from "./api";

const AUTH_KEY = ["auth"] as const;
const MIN_PASSWORD = 12;

export function useAuthStatus() {
  return useQuery({ queryKey: AUTH_KEY, queryFn: api.authStatus });
}

/** Drop every cached API answer and re-ask who is signed in. */
function resetSession(qc: QueryClient) {
  qc.removeQueries({ predicate: (q) => q.queryKey[0] !== AUTH_KEY[0] });
  return qc.invalidateQueries({ queryKey: AUTH_KEY });
}

/** Shows the app only once signed in (or when login is turned off). */
export function AuthGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const status = useAuthStatus();

  useEffect(() => {
    onUnauthorized(() => void resetSession(qc));
    return () => onUnauthorized(null);
  }, [qc]);

  if (status.isPending) {
    return <p className="page muted">Loading…</p>;
  }
  if (status.isError) {
    return (
      <div className="page">
        <p className="error">{status.error.message}</p>
        <button type="button" className="btn" onClick={() => status.refetch()}>
          Try again
        </button>
      </div>
    );
  }
  const s = status.data;
  if (s.enabled && s.setup_required) return <SetupForm />;
  if (s.enabled && !s.authenticated) return <LoginForm />;
  return <>{children}</>;
}

export function SignOutButton() {
  const qc = useQueryClient();
  const status = useAuthStatus();
  const logout = useMutation({
    mutationFn: api.logout,
    onSettled: () => resetSession(qc),
  });
  if (!status.data?.enabled || !status.data.authenticated) return null;
  return (
    <button
      type="button"
      className="btn"
      disabled={logout.isPending}
      onClick={() => logout.mutate()}
    >
      Sign out
    </button>
  );
}

function Field({
  label,
  ...input
}: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="auth-field">
      <span>{label}</span>
      <input {...input} />
    </label>
  );
}

function LoginForm() {
  const qc = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: api.login,
    onSuccess: () => resetSession(qc),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    login.mutate({ username, password });
  }

  return (
    <div className="page auth-page">
      <form className="card auth-card" onSubmit={submit}>
        <h1>Sign in</h1>
        <Field
          label="Username"
          autoComplete="username"
          autoCapitalize="none"
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {login.isError && (
          <p className="error" role="alert">
            {login.error.message}
          </p>
        )}
        <button
          type="submit"
          className="btn btn-primary"
          disabled={login.isPending}
        >
          Sign in
        </button>
      </form>
    </div>
  );
}

function SetupForm() {
  const qc = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const setup = useMutation({
    mutationFn: api.setup,
    onSuccess: () => resetSession(qc),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setup.reset();
    if (password.length < MIN_PASSWORD) {
      setProblem(`Use a password of at least ${MIN_PASSWORD} characters.`);
      return;
    }
    if (password !== confirm) {
      setProblem("The two passwords don't match.");
      return;
    }
    setProblem(null);
    setup.mutate({ username: username.trim(), password, confirm, code });
  }

  const message = problem ?? (setup.isError ? setup.error.message : null);

  return (
    <div className="page auth-page">
      <form className="card auth-card" onSubmit={submit}>
        <h1>Create your login</h1>
        <p className="muted">
          One login for the household. To prove you own this server, enter the
          setup code: run <code>docker logs realtor-api</code> on the Pi and
          look for “Virtual Realtor setup code”.
        </p>
        <Field
          label="Username"
          autoComplete="username"
          autoCapitalize="none"
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete="new-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <p className="muted auth-hint">
          At least {MIN_PASSWORD} characters. There is no in-app password
          change; the README explains how to reset it.
        </p>
        <Field
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          required
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
        />
        <Field
          label="Setup code"
          autoComplete="one-time-code"
          autoCapitalize="characters"
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        {message && (
          <p className="error" role="alert">
            {message}
          </p>
        )}
        <button
          type="submit"
          className="btn btn-primary"
          disabled={setup.isPending}
        >
          Create login
        </button>
      </form>
    </div>
  );
}
