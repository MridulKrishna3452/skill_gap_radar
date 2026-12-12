"use client";

import { useState } from "react";
import { ApiError, apiRequest } from "@/lib/api/client";
import { describeGoogleError, isGoogleSignInConfigured, startGoogleSignIn } from "@/lib/firebase/google";
import { useAuth } from "./auth-provider";

/**
 * Lets a signed-in password account attach a Google account whose email matches. This is the
 * only route by which an existing account gains Google sign-in.
 */
export function LinkGoogle() {
  const { user, reload } = useAuth();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  if (!user || user.google_linked || !isGoogleSignInConfigured()) return null;

  async function link() {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const token = await startGoogleSignIn({ popupOnly: true });
      if (!token) return;
      await apiRequest("/auth/google/link", { method: "POST", body: { id_token: token } });
      await reload();
      setMessage("Google account linked.");
    } catch (err) {
      if (err instanceof ApiError) setMessage(err.message);
      else {
        const described = describeGoogleError(err);
        if (!described.cancelled) setMessage(described.message);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="ml-2">
      <button type="button" onClick={() => void link()} disabled={busy} className="underline underline-offset-4 disabled:opacity-50">
        {busy ? "Linking…" : "Link your Google account"}
      </button>
      {message && <span role="status" className="ml-2">{message}</span>}
    </span>
  );
}
