import Link from "next/link";

import { AuthField, AuthShell } from "@/components/auth-shell";
import { company } from "@/lib/mock-data";

export default function SignInPage() {
  return (
    <AuthShell>
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[28px] font-semibold leading-9">Sign in</h1>
        <p className="text-[15px] leading-[22px] text-muted">Welcome back to {company.name}</p>
      </div>
      <AuthField id="email" label="Work email" type="email" autoComplete="username" placeholder="you@kestrellanesupply.example" />
      <AuthField
        id="password"
        label="Password"
        type="password"
        autoComplete="current-password"
        hint={`Forgot your password? Ask the Controller, ${company.controller}, to reset it.`}
      />
      {/* UI flow only: no authentication yet. */}
      <Link href="/overview" className="btn-primary h-12 text-[15px]">
        Sign in
      </Link>
      <p className="text-center text-sm text-muted">
        New here? <Link href="/signup">Create an account</Link> with your invite code.
      </p>
    </AuthShell>
  );
}
