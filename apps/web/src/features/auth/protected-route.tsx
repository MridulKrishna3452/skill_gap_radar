"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LoaderCircle } from "lucide-react";
import { useAuth } from "./auth-provider";

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { ready, user } = useAuth();
  const router = useRouter();
  useEffect(() => {
    if (ready && !user) router.replace("/login");
    if (ready && user && user.role !== "student") router.replace("/login?reason=student-access");
  }, [ready, user, router]);

  if (!ready || !user || user.role !== "student") {
    return (
      <div className="grid min-h-[50vh] place-items-center text-sm text-muted">
        <span className="inline-flex items-center gap-2"><LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> Checking your session</span>
      </div>
    );
  }
  return children;
}
