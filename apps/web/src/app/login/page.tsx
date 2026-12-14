import Link from "next/link";
import { LoginForm } from "@/features/auth/login-form";

export default function LoginPage() {
  return (
    <main className="grid min-h-screen bg-white lg:grid-cols-[1.05fr_.95fr]">
      <section className="flex flex-col justify-between bg-ink px-8 py-10 text-white sm:px-14 lg:px-20">
        <div className="text-lg font-semibold tracking-tight">Skill Gap Radar</div>
        <div className="max-w-xl py-16">
          <p className="mb-5 text-sm text-white/70">A workspace for work that stays yours</p>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight sm:text-6xl">Make your experience easier to see.</h1>
          <p className="mt-6 max-w-md leading-7 text-white/75">Compare your resume with the role you want. Every suggestion points back to evidence you already provided.</p>
        </div>
        <p className="text-xs text-white/55">Your original file is preserved.</p>
      </section>
      <section className="grid place-items-center px-6 py-12">
        <div className="w-full max-w-sm">
          <p className="text-sm font-medium text-muted">Welcome back</p>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight">Sign in to your workspace</h2>
          <p className="mt-3 mb-8 text-sm leading-6 text-muted">Use the student account connected to your Skill Gap Radar profile.</p>
          <LoginForm />
          <p className="mt-6 text-sm text-muted">New here? <Link href="/signup" className="font-medium text-ink underline underline-offset-4">Create an account</Link></p>
        </div>
      </section>
    </main>
  );
}
