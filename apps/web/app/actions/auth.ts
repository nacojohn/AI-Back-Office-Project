"use server";

import { redirect } from "next/navigation";

import { authenticate, registerWithInvite, type SignUpError } from "@/lib/auth/core";
import { PASSWORD_MIN_LENGTH } from "@/lib/auth/crypto";
import { clientIp, endSession, startSession } from "@/lib/auth/session";

export type FormState = { error?: string; values?: Record<string, string> };

const field = (form: FormData, name: string) => String(form.get(name) ?? "");

export async function signInAction(_prev: FormState, form: FormData): Promise<FormState> {
  const email = field(form, "email");
  const password = field(form, "password");
  if (!email || !password) {
    return { error: "Enter your email and password.", values: { email } };
  }

  const result = await authenticate(email, password, await clientIp());
  if (!result.ok) {
    return {
      error:
        result.error === "rate_limited"
          ? "Too many failed attempts. Wait 15 minutes, then try again."
          : "That email and password don't match an account.",
      values: { email },
    };
  }
  await startSession(result.user.id);
  redirect("/overview");
}

const signUpMessages: Record<SignUpError, string> = {
  missing_name: "Enter your full name.",
  invalid_email: "Enter a valid email address.",
  weak_password: `Use at least ${PASSWORD_MIN_LENGTH} characters for your password.`,
  email_taken: "An account with that email already exists. Sign in instead.",
  invalid_invite: "That invite code is not valid, has been used, or has expired.",
  rate_limited: "Too many attempts from this network. Wait an hour, then try again.",
};

export async function signUpAction(_prev: FormState, form: FormData): Promise<FormState> {
  const values = {
    fullName: field(form, "fullName"),
    email: field(form, "email"),
    inviteCode: field(form, "inviteCode"),
  };
  const result = await registerWithInvite(
    { ...values, password: field(form, "password") },
    await clientIp(),
  );
  if (!result.ok) return { error: signUpMessages[result.error], values };

  await startSession(result.user.id);
  redirect("/overview?welcome=1");
}

export async function signOutAction(): Promise<void> {
  await endSession();
  redirect("/");
}
