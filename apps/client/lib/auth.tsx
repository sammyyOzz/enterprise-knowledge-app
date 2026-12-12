"use client";

import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type Me, type SignupInput, fetchMe, login, logout, setUnauthorizedHandler, signup } from "./api";

const WORKSPACE_KEY = "ekp.workspaceId";

type Status = "loading" | "anonymous" | "authenticated";

interface AuthValue {
  status: Status;
  me: Me | null;
  /** The workspace the app is currently working in (always one the user belongs to). */
  workspaceId: string | null;
  setWorkspaceId: (id: string) => void;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (input: SignupInput) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<Status>("loading");
  const [preferred, setPreferred] = useState<string | null>(null);

  const apply = useCallback((next: Me | null) => {
    setMe(next);
    setStatus(next ? "authenticated" : "anonymous");
    if (next) {
      try {
        setPreferred(window.localStorage.getItem(WORKSPACE_KEY));
      } catch {
        // storage unavailable: fall back to the first workspace
      }
    }
  }, []);

  // Who am I? Asked once on load; the session lives in an httpOnly cookie the page can't read.
  useEffect(() => {
    let cancelled = false;
    fetchMe()
      .then((result) => {
        if (!cancelled) apply(result);
      })
      .catch(() => {
        if (!cancelled) apply(null);
      });
    return () => {
      cancelled = true;
    };
  }, [apply]);

  // Any 401 from the API (expired or revoked session) drops us back to the sign-in page.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setMe(null);
      setStatus("anonymous");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  const workspaceId = useMemo(() => {
    if (!me) return null;
    return me.workspaces.find((w) => w.id === preferred)?.id ?? me.workspaces[0]?.id ?? null;
  }, [me, preferred]);

  const setWorkspaceId = useCallback((id: string) => {
    try {
      window.localStorage.setItem(WORKSPACE_KEY, id);
    } catch {
      // the choice just won't persist
    }
    setPreferred(id);
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => apply(await login(email, password)),
    [apply],
  );
  const signUp = useCallback(async (input: SignupInput) => apply(await signup(input)), [apply]);

  const signOut = useCallback(async () => {
    try {
      await logout();
    } catch {
      // even if the server can't be reached, forget the session locally
    }
    apply(null);
    router.replace("/login");
  }, [apply, router]);

  const value = useMemo<AuthValue>(
    () => ({ status, me, workspaceId, setWorkspaceId, signIn, signUp, signOut }),
    [status, me, workspaceId, setWorkspaceId, signIn, signUp, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}