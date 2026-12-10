"use server";

import { revalidatePath } from "next/cache";

import { requireAdmin } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";

export type DisconnectState = { error?: string };

/** Revokes the QuickBooks tokens at Intuit and forgets the connection. */
export async function disconnectQboAction(): Promise<DisconnectState> {
  const admin = await requireAdmin();
  try {
    const res = await callBackend(admin, "qbo/disconnect", { method: "POST" });
    if (!res.ok) return { error: "QuickBooks could not be disconnected. Try again." };
  } catch {
    return { error: "The backend is unreachable. Try again." };
  }
  revalidatePath("/admin");
  return {};
}
