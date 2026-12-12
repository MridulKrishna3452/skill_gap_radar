import Link from "next/link";
import { GoogleButton, OrDivider } from "@/features/auth/google-button";
import { SignupForm } from "@/features/auth/signup-form";

export default function SignupPage() {
  return (
    <main className="grid min-h-screen bg-white lg:grid-cols-[1.05fr_.95fr]">
      <section className="flex flex-col justify-between bg-ink px-8 py-10 text-white sm:px-14 lg:px-20">
        <div className="text-lg font-semibold tracking-tight">Skill Gap Radar</div>
        <div className="max-w-xl py-16">
          <p className="mb-5 text-sm text-white/70">A workspace for work that stays yours</p>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight sm:text-6xl">Start with what you already have.</h1>
          <p className="mt-6 max-w-md leading-7 text-white/75">Create a student account to compare your resume with the role you want.</p>
        </div>
        <p className="text-xs text-white/55">Your original file is preserved.</p>
      </section>
      <section className="grid place-items-center px-6 py-12">
        <div className="w-full max-w-sm">
          <p className="text-sm font-medium text-muted">Create your account</p>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight">Join Skill Gap Radar</h2>
          <p className="mt-3 mb-8 text-sm leading-6 text-muted">Sign up with Google or an email address. New accounts are student accounts.</p>
          <div className="space-y-5">
            <GoogleButton label="Sign up with Google" />
            <OrDivider />
            <SignupForm />
          </div>
          <p className="mt-6 text-sm text-muted">Already have an account? <Link href="/login" className="font-medium text-ink underline underline-offset-4">Sign in</Link></p>
        </div>
      </section>
    </main>
  );
}
