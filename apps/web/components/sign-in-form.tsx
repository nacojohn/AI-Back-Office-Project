"use client";

import Link from "next/link";
import { useActionState } from "react";

import { signInAction, type FormState } from "@/app/actions/auth";
import { AuthField, FormError, SupportEmailLink } from "@/components/auth-shell";

export function SignInForm({ controller }: { controller: string }) {
  const [state, action, pending] = useActionState<FormState, FormData>(signInAction, {});
  return (
    <form action={action} className="flex flex-col gap-5">
      <FormError message={state.error} />
      <AuthField
        id="email"
        name="email"
        label="Work email"
        type="email"
        autoComplete="username"
        required
        defaultValue={state.values?.email}
        key={`email-${state.values?.email ?? ""}`}
      />
      <AuthField
        id="password"
        name="password"
        label="Password"
        type="password"
        autoComplete="current-password"
        required
        hint={
          <>
            Forgot your password? Ask the Controller, {controller}, or email <SupportEmailLink /> for
            a reset.
          </>
        }
      />
      <button type="submit" disabled={pending} className="btn-primary h-12 text-[15px] disabled:opacity-60">
        {pending ? "Signing in..." : "Sign in"}
      </button>
      <p className="text-center text-sm text-muted">
        New here? <Link href="/signup">Create an account</Link> with your invite code.
      </p>
    </form>
  );
}
