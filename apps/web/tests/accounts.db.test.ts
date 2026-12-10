/**
 * Integration tests against the database in apps/web/.env (the Neon dev branch).
 * Every row they create uses the @test.invalid domain and is removed afterwards.
 */
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import {
  LIMITS,
  authenticate,
  createInvite,
  createSession,
  deleteSession,
  getUserForSession,
  registerWithInvite,
  resetPassword,
} from "@/lib/auth/core";
import { hashPassword } from "@/lib/auth/crypto";
import { db } from "@/lib/db";

const hasDb = Boolean(process.env.DATABASE_URL);
const run = Date.now().toString(36);
const email = (name: string) => `${name}-${run}@test.invalid`;
const IP = `test-${run}`;
const PASSWORD = "correct-horse-battery-lamp";

let adminId = "";

async function cleanup() {
  const sql = db();
  await sql`DELETE FROM invite_codes WHERE created_by IN (SELECT id FROM users WHERE email LIKE ${`%-${run}@test.invalid`})`;
  await sql`DELETE FROM users WHERE email LIKE ${`%-${run}@test.invalid`}`;
  await sql`DELETE FROM auth_attempts WHERE email LIKE ${`%-${run}@test.invalid`} OR ip LIKE ${`test-${run}%`}`;
}

describe.skipIf(!hasDb)("accounts (database)", () => {
  beforeAll(async () => {
    const rows = await db()`INSERT INTO users (email, password_hash, full_name, access_level)
      VALUES (${email("admin")}, ${await hashPassword(PASSWORD)}, 'Test Admin', 'admin') RETURNING id`;
    adminId = String(rows[0].id);
  });
  afterAll(cleanup);

  it("signs in with the right password only, case-insensitive email", async () => {
    const ok = await authenticate(email("ADMIN").replace("ADMIN", "Admin"), PASSWORD, IP);
    expect(ok).toMatchObject({ ok: true, user: { access: "admin", fullName: "Test Admin" } });
    expect(await authenticate(email("admin"), "wrong-password-here", IP)).toEqual({ ok: false, error: "invalid" });
    expect(await authenticate(email("nobody"), PASSWORD, IP)).toEqual({ ok: false, error: "invalid" });
  });

  it("locks an email after too many failed sign-ins, even with the right password", async () => {
    const target = email("locked");
    await db()`INSERT INTO users (email, password_hash, access_level)
      VALUES (${target}, ${await hashPassword(PASSWORD)}, 'staff')`;
    for (let i = 0; i < LIMITS.signInPerEmail.max; i++) {
      await authenticate(target, "wrong-password-here", `${IP}-lock`);
    }
    expect(await authenticate(target, PASSWORD, `${IP}-lock`)).toEqual({ ok: false, error: "rate_limited" });
  });

  it("creates a Staff account with a valid invite, and the invite works once", async () => {
    const invite = await createInvite(adminId);
    expect(invite.code).toMatch(/^KLS-/);

    const first = await registerWithInvite(
      { fullName: " Luis  Ortega ", email: email("luis"), password: PASSWORD, inviteCode: invite.code.toLowerCase() },
      IP,
    );
    expect(first).toMatchObject({ ok: true, user: { access: "staff", fullName: "Luis Ortega" } });

    const second = await registerWithInvite(
      { fullName: "Second", email: email("second"), password: PASSWORD, inviteCode: invite.code },
      IP,
    );
    expect(second).toEqual({ ok: false, error: "invalid_invite" });
  });

  it("refuses bad sign-up input without spending the invite", async () => {
    const invite = await createInvite(adminId);
    const base = { fullName: "Someone", email: email("someone"), password: PASSWORD, inviteCode: invite.code };
    expect(await registerWithInvite({ ...base, password: "short" }, IP)).toEqual({ ok: false, error: "weak_password" });
    expect(await registerWithInvite({ ...base, email: "not-an-email" }, IP)).toEqual({ ok: false, error: "invalid_email" });
    expect(await registerWithInvite({ ...base, email: email("admin") }, IP)).toEqual({ ok: false, error: "email_taken" });
    expect(await registerWithInvite({ ...base, inviteCode: "KLS-NOPE-2026" }, IP)).toEqual({ ok: false, error: "invalid_invite" });
    // The real code is still unused after all of those.
    expect(await registerWithInvite(base, IP)).toMatchObject({ ok: true });
  });

  it("rejects an expired invite", async () => {
    const code = `KLS-EXPD-${run}`.slice(0, 32);
    await db()`INSERT INTO invite_codes (code, created_by, expires_at) VALUES (${code}, ${adminId}, now() - interval '1 minute')`;
    const r = await registerWithInvite(
      { fullName: "Late", email: email("late"), password: PASSWORD, inviteCode: code },
      IP,
    );
    expect(r).toEqual({ ok: false, error: "invalid_invite" });
  });

  it("creates, reads and deletes sessions; only the token hash is stored", async () => {
    const { token } = await createSession(adminId);
    expect((await getUserForSession(token))?.id).toBe(adminId);
    const stored = await db()`SELECT 1 FROM sessions WHERE id = ${token}`;
    expect(stored.length).toBe(0);
    await deleteSession(token);
    expect(await getUserForSession(token)).toBeNull();
    expect(await getUserForSession("made-up-token")).toBeNull();
  });

  it("password reset sets a new password and signs the user out", async () => {
    const target = email("reset");
    const rows = await db()`INSERT INTO users (email, password_hash, access_level)
      VALUES (${target}, ${await hashPassword(PASSWORD)}, 'staff') RETURNING id`;
    const id = String(rows[0].id);
    const { token } = await createSession(id);

    const temp = await resetPassword(id);
    expect(temp).toBeTruthy();
    expect(await getUserForSession(token)).toBeNull();
    expect(await authenticate(target, PASSWORD, `${IP}-reset`)).toEqual({ ok: false, error: "invalid" });
    expect(await authenticate(target, temp!, `${IP}-reset`)).toMatchObject({ ok: true });
  });
});
