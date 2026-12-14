"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "./auth-provider";
import { GoogleButton, OrDivider } from "./google-button";

export function LoginForm() {
  const { signIn } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await signIn(email, password);
      router.replace("/cowork");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We could not sign you in. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
    <GoogleButton />
    <OrDivider />
    <form onSubmit={submit} className="space-y-5" aria-label="Sign in">
      <div className="space-y-2"><label htmlFor="email">Email</label><Input id="email" name="email" autoComplete="username" type="email" required maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} /></div>
      <div className="space-y-2"><label htmlFor="password">Password</label><Input id="password" name="password" autoComplete="current-password" type="password" required value={password} onChange={(event) => setPassword(event.target.value)} /></div>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <Button className="w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
    </form>
    </div>
  );
}
