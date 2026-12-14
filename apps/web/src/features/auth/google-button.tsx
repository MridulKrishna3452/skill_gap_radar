"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api/client";
import {
  completeGoogleRedirect,
  describeGoogleError,
  isGoogleSignInConfigured,
  startGoogleSignIn,
} from "@/lib/firebase/google";
import { Button } from "@/components/ui/button";
import { useAuth } from "./auth-provider";

function GoogleMark() {
  return (
    <svg viewBox="0 0 48 48" className="size-5" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z" />
      <path fill="#FBBC05" d="M10.5 28.7a14.5 14.5 0 0 1 0-9.4l-7.9-6.1a24 24 0 0 0 0 21.6l7.9-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z" />
    </svg>
  );
}

/** "Continue with Google": signs in or signs up, then lands on the workspace. */
export function GoogleButton({ label = "Continue with Google" }: { label?: string }) {
  const { signInWithGoogle } = useAuth();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inFlight = useRef(false); // blocks a second request before React re-renders
  const configured = isGoogleSignInConfigured();

  const exchange = useCallback(
    async (idToken: string) => {
      await signInWithGoogle(idToken);
      router.replace("/cowork");
    },
    [signInWithGoogle, router],
  );

  const fail = useCallback((err: unknown) => {
    if (err instanceof ApiError) setError(err.message);
    else {
      const described = describeGoogleError(err);
      if (!described.cancelled) setError(described.message);
    }
  }, []);

  const run = useCallback(
    async (action: () => Promise<void>) => {
      if (inFlight.current) return;
      inFlight.current = true;
      setError("");
      setBusy(true);
      try {
        await action();
      } catch (err) {
        fail(err);
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [fail],
  );

  // Returning from a redirect sign-in (phones, or a blocked pop-up).
  useEffect(() => {
    if (!configured) return;
    let alive = true;
    completeGoogleRedirect()
      .then((token) => (token && alive ? run(() => exchange(token)) : undefined))
      .catch((err: unknown) => {
        if (alive) fail(err);
      });
    return () => {
      alive = false;
    };
  }, [configured, run, exchange, fail]);

  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant="secondary"
        className="w-full"
        disabled={busy || !configured}
        aria-busy={busy}
        onClick={() =>
          void run(async () => {
            const token = await startGoogleSignIn();
            if (token) await exchange(token);
          })
        }
      >
        <GoogleMark />
        {busy ? "Connecting to Google…" : label}
      </Button>
      {!configured && <p className="text-xs text-muted">Google sign-in is not set up on this site yet.</p>}
      {error && (
        <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      )}
    </div>
  );
}

export function OrDivider() {
  return (
    <div className="flex items-center gap-3 text-xs uppercase tracking-wide text-muted" role="separator" aria-label="or">
      <span className="h-px flex-1 bg-line" />
      or
      <span className="h-px flex-1 bg-line" />
    </div>
  );
}
