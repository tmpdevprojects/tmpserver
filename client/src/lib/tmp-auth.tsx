import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type TMPRole = "owner" | "admin" | "viewer";
export type TMPUser = { id: string; email: string; role: TMPRole; mfaEmail: boolean };
export type TMPAuthStatus = { initialized: boolean; ownerConfigured: boolean; mfaAvailable: boolean };

type TMPAuthContextValue = {
  user: TMPUser | null;
  status: TMPAuthStatus | null;
  loading: boolean;
  securityError: string;
  request: (path: string, init?: RequestInit) => Promise<Response>;
  reload: () => Promise<void>;
  setAuthenticatedUser: (user: TMPUser | null) => void;
  signOut: () => Promise<void>;
};

const hostApiUrl = (import.meta.env.VITE_HOST_API_URL as string | undefined)?.trim().replace(/\/$/, "") ?? "";
const TMPAuthContext = createContext<TMPAuthContextValue | null>(null);

export function TMPAuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<TMPUser | null>(null);
  const [status, setStatus] = useState<TMPAuthStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [securityError, setSecurityError] = useState("");

  const request = useCallback(async (path: string, init: RequestInit = {}) => {
    if (!hostApiUrl) throw new Error("The TMP host API URL is not configured in this website build.");
    const headers = new Headers(init.headers);
    headers.set("X-Requested-With", "XmlHttpRequest");
    return fetch(`${hostApiUrl}${path}`, { ...init, headers, credentials: "include", cache: init.cache ?? "no-store" });
  }, []);

  const reload = useCallback(async () => {
    setLoading(true);
    setSecurityError("");
    try {
      const statusResponse = await request("/api/auth/status");
      const statusPayload = await statusResponse.json().catch(() => ({})) as TMPAuthStatus & { error?: string };
      if (!statusResponse.ok) throw new Error(statusPayload.error || "TMP account security is unavailable.");
      setStatus(statusPayload);
      const sessionResponse = await request("/api/auth/session");
      if (sessionResponse.status === 401) {
        setUser(null);
      } else {
        const sessionPayload = await sessionResponse.json().catch(() => ({})) as { user?: TMPUser; error?: string };
        if (!sessionResponse.ok || !sessionPayload.user) throw new Error(sessionPayload.error || "The saved TMP session could not be verified.");
        setUser(sessionPayload.user);
      }
    } catch (failure) {
      setUser(null);
      setStatus(null);
      setSecurityError(failure instanceof Error ? failure.message : "TMP account security is unavailable.");
    } finally {
      setLoading(false);
    }
  }, [request]);

  useEffect(() => { void reload(); }, [reload]);

  const setAuthenticatedUser = useCallback((next: TMPUser | null) => setUser(next), []);
  const signOut = useCallback(async () => {
    try {
      const response = await request("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      if (!response.ok) throw new Error("The server could not revoke the TMP session.");
    } finally {
      setUser(null);
    }
  }, [request]);

  const value = useMemo(() => ({ user, status, loading, securityError, request, reload, setAuthenticatedUser, signOut }), [user, status, loading, securityError, request, reload, setAuthenticatedUser, signOut]);
  return <TMPAuthContext.Provider value={value}>{children}</TMPAuthContext.Provider>;
}

export function useTMPAuth() {
  const value = useContext(TMPAuthContext);
  if (!value) throw new Error("useTMPAuth must be used within TMPAuthProvider.");
  return value;
}
