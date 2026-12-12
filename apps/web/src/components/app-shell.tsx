"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookOpen, BriefcaseBusiness, FileText, LineChart, LogOut, MessageCircle, Radar } from "lucide-react";
import { useAuth } from "@/features/auth/auth-provider";
import { LinkGoogle } from "@/features/auth/link-google";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const navigation = [
  { href: "/cowork", label: "Cowork", Icon: Radar },
  { href: "/resumes", label: "Resumes", Icon: FileText },
  { href: "/jobs", label: "Jobs", Icon: BriefcaseBusiness },
  { href: "/roadmaps", label: "Roadmaps", Icon: BookOpen },
  { href: "/forecasts", label: "Forecasts", Icon: LineChart },
  { href: "/assistant", label: "Assistant", Icon: MessageCircle },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, signOut } = useAuth();
  return (
    <div className="min-h-screen bg-paper text-ink">
      <a href="#main-content" className="sr-only z-50 rounded-md bg-white p-3 text-ink focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:ring-2 focus:ring-ink">Skip to main content</a>
      <header className="sticky top-0 z-20 border-b border-line bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-4 px-4 py-3 sm:px-6 lg:px-8">
          <Link href="/cowork" className="inline-flex items-center gap-2.5 rounded-sm text-lg font-semibold tracking-tight focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink" aria-label="Skill Gap Radar home">
            <span className="grid size-9 place-items-center rounded-lg bg-ink text-white"><Radar className="size-5" aria-hidden="true" /></span>
            <span className="hidden xl:inline">Skill Gap Radar</span>
          </Link>
          <nav aria-label="Main navigation" className="flex items-center gap-1">
            {navigation.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              const Icon = item.Icon;
              return <Link key={item.href} href={item.href} aria-label={item.label} title={item.label} aria-current={active ? "page" : undefined} className={cn("inline-flex min-h-11 items-center gap-2 rounded-md px-2 py-2 text-sm font-medium text-muted hover:bg-paper hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink sm:px-3", active && "bg-paper text-ink")}><Icon className="size-4" aria-hidden="true" /><span className="hidden lg:inline">{item.label}</span></Link>;
            })}
          </nav>
          <div className="flex items-center gap-3">
            <span className="hidden max-w-40 truncate text-sm text-muted xl:block">{user?.email}</span>
            <Button variant="quiet" size="small" aria-label="Sign out" onClick={() => void signOut()}><LogOut className="size-4" aria-hidden="true" /><span className="hidden lg:inline">Sign out</span></Button>
          </div>
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="mx-auto max-w-[1440px] scroll-mt-20 px-4 py-8 sm:px-6 lg:px-8">{children}</main>
      <footer className="mx-auto max-w-[1440px] px-4 pb-8 text-xs text-muted sm:px-6 lg:px-8">Your original resume stays unchanged. Every suggestion waits for your review.<LinkGoogle /></footer>
    </div>
  );
}
