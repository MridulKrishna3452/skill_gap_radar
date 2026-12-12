"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, apiRequest } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "./auth-provider";

export function SignupForm() {
  const { signIn } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await apiRequest("/auth/register", { method: "POST", authenticated: false, body: { email, password } });
      await signIn(email, password);
      router.replace("/cowork");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We could not create your account. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5" aria-label="Create account">
      <div className="space-y-2"><label htmlFor="email">Email</label><Input id="email" name="email" autoComplete="username" type="email" required maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} /></div>
      <div className="space-y-2"><label htmlFor="password">Password</label><Input id="password" name="password" autoComplete="new-password" type="password" required minLength={12} maxLength={128} aria-describedby="password-help" value={password} onChange={(event) => setPassword(event.target.value)} /><p id="password-help" className="text-xs text-muted">At least 12 characters.</p></div>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <Button className="w-full" disabled={busy}>{busy ? "Creating account…" : "Create account"}</Button>
    </form>
  );
}
