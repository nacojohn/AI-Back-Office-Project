"use client";

import Link from "next/link";
import { useActionState } from "react";

import { signUpAction, type FormState } from "@/app/actions/auth";
import { AuthField, FormError } from "@/components/auth-shell";

export function SignUpForm({ minPasswordLength }: { minPasswordLength: number }) {
  const [state, action, pending] = useActionState<FormState, FormData>(signUpAction, {});
  const v = state.values ?? {};
  // Re-mount fields after an error so they show the submitted values again.
  const k = JSON.stringify(v);
  return (
    <form action={action} className="flex flex-col gap-5">
      <FormError message={state.error} />
      <AuthField key={`n${k}`} id="fullName" name="fullName" label="Full name" type="text" autoComplete="name" required defaultValue={v.fullName} />
      <AuthField key={`e${k}`} id="email" name="email" label="Work email" type="email" autoComplete="email" required defaultValue={v.email} />
      <AuthField
        id="password"
        name="password"
        label="Password"
        type="password"
        autoComplete="new-password"
        required
        minLength={minPasswordLength}
        hint={`At least ${minPasswordLength} characters (IT-03, Section 2).`}
      />
      <AuthField
        key={`i${k}`}
        id="inviteCode"
        name="inviteCode"
        label="Invite code"
        type="text"
        autoComplete="off"
        required
        placeholder="KLS-XXXX-2026"
        defaultValue={v.inviteCode}
        className="field uppercase tracking-[0.04em]"
      />
      <button type="submit" disabled={pending} className="btn-primary h-12 text-[15px] disabled:opacity-60">
        {pending ? "Creating account..." : "Create account"}
      </button>
      <p className="text-center text-sm text-muted">
        Already have an account? <Link href="/">Sign in</Link>
      </p>
    </form>
  );
}
