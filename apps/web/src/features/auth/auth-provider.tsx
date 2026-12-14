"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiRequest, getAccessToken, setAccessToken } from "@/lib/api/client";
import type { User } from "@/lib/api/types";

type AuthValue = {
  user: User | null;
  ready: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signInWithGoogle: (idToken: string) => Promise<void>;
  signOut: () => Promise<void>;
  reload: () => Promise<void>;
};

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const reload = useCallback(async () => {
    if (!getAccessToken()) {
      setReady(true);
      return;
    }
    try {
      const current = await apiRequest<User>("/me");
      setUser(current);
    } catch {
      setAccessToken(null);
      setUser(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    let alive = true;
    void apiRequest<{ access_token: string }>("/auth/refresh", {
      method: "POST",
      authenticated: false,
    })
      .then((token) => {
        if (alive) setAccessToken(token.access_token);
      })
      .catch(() => {
        if (alive) setAccessToken(null);
      })
      .finally(() => {
        if (alive) void reload();
      });
    return () => {
      alive = false;
    };
  }, [reload]);

  const signIn = useCallback(async (email: string, password: string) => {
    const token = await apiRequest<{ access_token: string }>("/auth/login", {
      method: "POST",
      authenticated: false,
      body: { email, password },
    });
    setAccessToken(token.access_token);
    const current = await apiRequest<User>("/me");
    setUser(current);
    setReady(true);
  }, []);

  const signInWithGoogle = useCallback(async (idToken: string) => {
    const token = await apiRequest<{ access_token: string }>("/auth/google", {
      method: "POST",
      authenticated: false,
      body: { id_token: idToken },
    });
    setAccessToken(token.access_token);
    const current = await apiRequest<User>("/me");
    setUser(current);
    setReady(true);
  }, []);

  const signOut = useCallback(async () => {
    await apiRequest<void>("/auth/logout", { method: "POST", authenticated: false }).catch(() => undefined);
    setAccessToken(null);
    setUser(null);
    setReady(true);
  }, []);

  const value = useMemo(
    () => ({ user, ready, signIn, signInWithGoogle, signOut, reload }),
    [user, ready, signIn, signInWithGoogle, signOut, reload],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
