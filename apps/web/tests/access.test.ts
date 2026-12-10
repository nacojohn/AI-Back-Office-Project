/**
 * Phase 1 "done when": Staff can't reach Admin pages or Admin actions.
 * Cookies, redirects and the database are mocked; no network or database needed.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { User } from "@/lib/auth/core";

const state = vi.hoisted(() => ({ token: undefined as string | undefined, user: null as User | null }));

vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "bo_session" && state.token ? { name, value: state.token } : undefined),
    set: vi.fn(),
    delete: vi.fn(),
  }),
  headers: async () => new Headers(),
}));

// Next's redirect() throws to stop rendering; mimic that so callers stop too.
vi.mock("next/navigation", () => ({
  redirect: (url: string) => {
    throw new Error(`NEXT_REDIRECT ${url}`);
  },
}));

vi.mock("next/cache", () => ({ revalidatePath: vi.fn() }));

vi.mock("@/lib/auth/core", () => ({
  getUserForSession: vi.fn(async (token: string) => (token === state.token ? state.user : null)),
  createSession: vi.fn(),
  deleteSession: vi.fn(),
  createInvite: vi.fn(async () => ({ code: "KLS-TEST-2026", expiresAt: "2026-12-17T00:00:00.000Z" })),
  resetPassword: vi.fn(async () => "temporary-password-123"),
}));

const { createInvite, resetPassword } = await import("@/lib/auth/core");
const { requireAdmin, requireUser } = await import("@/lib/auth/session");
const { createInviteAction, resetPasswordAction } = await import("@/app/actions/admin");

const ADMIN: User = { id: "a0000000-0000-4000-8000-000000000001", email: "admin@test.invalid", fullName: "Test Admin", access: "admin" };
const STAFF: User = { id: "s0000000-0000-4000-8000-000000000002", email: "staff@test.invalid", fullName: "Test Staff", access: "staff" };

function signIn(user: User | null) {
  state.token = user ? `token-${user.id}` : undefined;
  state.user = user;
}

function resetForm(userId: string) {
  const form = new FormData();
  form.set("userId", userId);
  return form;
}

beforeEach(() => {
  vi.clearAllMocks();
  signIn(null);
});

describe("page guards", () => {
  it("sends a signed-out visitor to sign-in", async () => {
    await expect(requireUser()).rejects.toThrow("NEXT_REDIRECT /");
    await expect(requireAdmin()).rejects.toThrow("NEXT_REDIRECT /");
  });

  it("lets Staff into Staff pages but sends them away from Admin pages", async () => {
    signIn(STAFF);
    await expect(requireUser()).resolves.toEqual(STAFF);
    await expect(requireAdmin()).rejects.toThrow("NEXT_REDIRECT /overview");
  });

  it("lets the Admin into Admin pages", async () => {
    signIn(ADMIN);
    await expect(requireAdmin()).resolves.toEqual(ADMIN);
  });

  it("treats an unknown or expired session token as signed out", async () => {
    signIn(STAFF);
    state.user = null; // the session row is gone
    await expect(requireUser()).rejects.toThrow("NEXT_REDIRECT /");
  });
});

describe("admin actions", () => {
  it("refuse Staff before doing anything", async () => {
    signIn(STAFF);
    await expect(createInviteAction()).rejects.toThrow("NEXT_REDIRECT /overview");
    await expect(resetPasswordAction({}, resetForm(ADMIN.id))).rejects.toThrow("NEXT_REDIRECT /overview");
    expect(createInvite).not.toHaveBeenCalled();
    expect(resetPassword).not.toHaveBeenCalled();
  });

  it("refuse a signed-out caller", async () => {
    await expect(createInviteAction()).rejects.toThrow("NEXT_REDIRECT /");
    expect(createInvite).not.toHaveBeenCalled();
  });

  it("let the Admin create an invite", async () => {
    signIn(ADMIN);
    await expect(createInviteAction()).resolves.toMatchObject({ code: "KLS-TEST-2026" });
    expect(createInvite).toHaveBeenCalledWith(ADMIN.id);
  });

  it("let the Admin reset another user's password, but not their own", async () => {
    signIn(ADMIN);
    await expect(resetPasswordAction({}, resetForm(STAFF.id))).resolves.toEqual({ password: "temporary-password-123" });
    expect(resetPassword).toHaveBeenCalledWith(STAFF.id);

    vi.mocked(resetPassword).mockClear();
    await expect(resetPasswordAction({}, resetForm(ADMIN.id))).resolves.toEqual({ error: "Choose another user." });
    await expect(resetPasswordAction({}, resetForm(""))).resolves.toEqual({ error: "Choose another user." });
    expect(resetPassword).not.toHaveBeenCalled();
  });
});
