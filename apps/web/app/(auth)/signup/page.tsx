import Link from "next/link";

import { AuthField, AuthShell } from "@/components/auth-shell";
import { company } from "@/lib/mock-data";

export default function SignUpPage() {
  return (
    <AuthShell>
      <div className="flex flex-col gap-2">
        <h1 className="font-display text-[28px] font-semibold leading-9">Create your account</h1>
        <p className="text-[15px] leading-[22px] text-muted">
          You need an invite code from the Controller, {company.controller}.
        </p>
      </div>
      <AuthField id="name" label="Full name" type="text" autoComplete="name" />
      <AuthField id="email" label="Work email" type="email" autoComplete="email" placeholder="you@kestrellanesupply.example" />
      <AuthField
        id="password"
        label="Password"
        type="password"
        autoComplete="new-password"
        hint="At least 14 characters (IT-03, Section 2)."
      />
      <AuthField id="invite" label="Invite code" type="text" placeholder="KLS-XXXX-2026" className="field tracking-[0.04em]" />
      {/* UI flow only: no account creation yet. */}
      <Link href="/overview" className="btn-primary h-12 text-[15px]">
        Create account
      </Link>
      <p className="text-center text-sm text-muted">
        Already have an account? <Link href="/">Sign in</Link>
      </p>
    </AuthShell>
  );
}
