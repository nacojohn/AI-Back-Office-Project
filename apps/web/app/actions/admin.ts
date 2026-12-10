"use server";

import { revalidatePath } from "next/cache";

import { createInvite, resetPassword } from "@/lib/auth/core";
import { requireAdmin } from "@/lib/auth/session";

export type InviteState = { code?: string; expiresAt?: string; error?: string };

export async function createInviteAction(): Promise<InviteState> {
  const admin = await requireAdmin();
  const invite = await createInvite(admin.id);
  revalidatePath("/admin");
  return invite;
}

export type ResetState = { password?: string; error?: string };

export async function resetPasswordAction(_prev: ResetState, form: FormData): Promise<ResetState> {
  const admin = await requireAdmin();
  const userId = String(form.get("userId") ?? "");
  if (!userId || userId === admin.id) return { error: "Choose another user." };
  const password = await resetPassword(userId);
  return password ? { password } : { error: "User not found." };
}
