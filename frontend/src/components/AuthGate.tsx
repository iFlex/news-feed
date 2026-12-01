import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";

/** Shows the login screen when login is enabled and there's no valid session. */
export function AuthGate({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["auth"], queryFn: api.authStatus, staleTime: 60_000, retry: 2 });

  useEffect(() => {
    const onUnauthorized = () => qc.invalidateQueries({ queryKey: ["auth"] });
    window.addEventListener("newsfeed:unauthorized", onUnauthorized);
    return () => window.removeEventListener("newsfeed:unauthorized", onUnauthorized);
  }, [qc]);

  if (status.isPending) return <div className="login-shell" />;
  if (status.isError) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <h1 className="brand">Newsfeed</h1>
          <p className="error">Can't reach the server: {status.error.message}</p>
          <button className="btn" onClick={() => status.refetch()}>
            Try again
          </button>
        </div>
      </div>
    );
  }
  if (status.data.enabled && !status.data.authenticated) return <LoginPage />;
  return <>{children}</>;
}

function LoginPage() {
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const login = useMutation({
    mutationFn: () => api.login(password, remember),
    onSuccess: (data) => {
      qc.clear();
      qc.setQueryData(["auth"], data);
    },
  });

  return (
    <div className="login-shell">
      <form
        className="login-card"
        onSubmit={(e) => {
          e.preventDefault();
          if (password) login.mutate();
        }}
      >
        <h1 className="brand">Newsfeed</h1>
        <label htmlFor="password" className="muted small">
          Password
        </label>
        <input
          id="password"
          className="input"
          type="password"
          autoComplete="current-password"
          autoFocus
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <label className="check small">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Keep me signed in on this device
        </label>
        {login.isError && <p className="error small">{login.error.message}</p>}
        <button className="btn primary" disabled={!password || login.isPending}>
          {login.isPending ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

/** Small "Sign out" button, shown only when login is enabled. */
export function SignOutButton() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["auth"], queryFn: api.authStatus, staleTime: 60_000 });
  const logout = useMutation({
    mutationFn: api.logout,
    onSuccess: (data) => {
      qc.clear();
      qc.setQueryData(["auth"], data);
    },
  });
  if (!status.data?.enabled) return null;
  return (
    <button className="btn ghost small" onClick={() => logout.mutate()} disabled={logout.isPending}>
      Sign out
    </button>
  );
}
