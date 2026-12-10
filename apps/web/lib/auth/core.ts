import "server-only";

import { randomUUID } from "node:crypto";

import { db } from "@/lib/db";

import {
  PASSWORD_MIN_LENGTH,
  getDummyHash,
  hashPassword,
  newInviteCode,
  newSessionToken,
  newTemporaryPassword,
  sha256,
  verifyPassword,
} from "./crypto";

export type AccessLevel = "admin" | "staff";

export type User = {
  id: string;
  email: string;
  fullName: string;
  access: AccessLevel;
};

export const SESSION_DAYS = 7;
export const INVITE_DAYS = 7;

/** Failed attempts allowed in the window before further tries are refused. */
export const LIMITS = {
  signInPerEmail: { max: 5, minutes: 15 },
  signInPerIp: { max: 20, minutes: 15 },
  signUpPerIp: { max: 10, minutes: 60 },
};

type Row = Record<string, unknown>;

function toUser(r: Row): User {
  return {
    id: String(r.id),
    email: String(r.email),
    fullName: String(r.full_name ?? ""),
    access: r.access_level === "admin" ? "admin" : "staff",
  };
}

export function normalizeEmail(email: string): string {
  return email.trim().toLowerCase();
}

export function isValidEmail(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) && email.length <= 320;
}

// ---------------------------------------------------------------- rate limits

async function failedAttempts(
  kind: "sign_in" | "sign_up",
  by: { email?: string; ip?: string },
  minutes: number,
): Promise<number> {
  const sql = db();
  const rows = by.email
    ? await sql`SELECT count(*)::int AS n FROM auth_attempts
        WHERE kind = ${kind} AND email = ${by.email} AND NOT succeeded
          AND created_at > now() - make_interval(mins => ${minutes})`
    : await sql`SELECT count(*)::int AS n FROM auth_attempts
        WHERE kind = ${kind} AND ip = ${by.ip ?? null} AND NOT succeeded
          AND created_at > now() - make_interval(mins => ${minutes})`;
  return Number(rows[0]?.n ?? 0);
}

async function recordAttempt(
  kind: "sign_in" | "sign_up",
  email: string | null,
  ip: string | null,
  succeeded: boolean,
): Promise<void> {
  await db()`INSERT INTO auth_attempts (kind, email, ip, succeeded)
    VALUES (${kind}, ${email}, ${ip}, ${succeeded})`;
}

async function signInLimited(email: string, ip: string | null): Promise<boolean> {
  const [byEmail, byIp] = await Promise.all([
    failedAttempts("sign_in", { email }, LIMITS.signInPerEmail.minutes),
    ip ? failedAttempts("sign_in", { ip }, LIMITS.signInPerIp.minutes) : Promise.resolve(0),
  ]);
  return byEmail >= LIMITS.signInPerEmail.max || byIp >= LIMITS.signInPerIp.max;
}

// ------------------------------------------------------------------- sign in

export type SignInResult =
  | { ok: true; user: User }
  | { ok: false; error: "invalid" | "rate_limited" };

export async function authenticate(
  rawEmail: string,
  password: string,
  ip: string | null,
): Promise<SignInResult> {
  const email = normalizeEmail(rawEmail);
  if (await signInLimited(email, ip)) return { ok: false, error: "rate_limited" };

  const rows = await db()`SELECT id, email, full_name, access_level, password_hash
    FROM users WHERE email = ${email}`;
  const row = rows[0];
  // Verify against a dummy hash for unknown emails so timing does not reveal them.
  const ok = await verifyPassword(
    row ? String(row.password_hash) : await getDummyHash(),
    password,
  );
  const succeeded = Boolean(row) && ok;
  await recordAttempt("sign_in", email, ip, succeeded);
  return succeeded ? { ok: true, user: toUser(row) } : { ok: false, error: "invalid" };
}

// ------------------------------------------------------------------- sign up

export type SignUpInput = {
  fullName: string;
  email: string;
  password: string;
  inviteCode: string;
};

export type SignUpError =
  | "missing_name"
  | "invalid_email"
  | "weak_password"
  | "email_taken"
  | "invalid_invite"
  | "rate_limited";

export type SignUpResult = { ok: true; user: User } | { ok: false; error: SignUpError };

export async function registerWithInvite(
  input: SignUpInput,
  ip: string | null,
): Promise<SignUpResult> {
  const fullName = input.fullName.trim().replace(/\s+/g, " ").slice(0, 120);
  const email = normalizeEmail(input.email);
  const code = input.inviteCode.trim().toUpperCase();

  if (!fullName) return { ok: false, error: "missing_name" };
  if (!isValidEmail(email)) return { ok: false, error: "invalid_email" };
  if (input.password.length < PASSWORD_MIN_LENGTH) return { ok: false, error: "weak_password" };

  if (ip && (await failedAttempts("sign_up", { ip }, LIMITS.signUpPerIp.minutes)) >= LIMITS.signUpPerIp.max) {
    return { ok: false, error: "rate_limited" };
  }

  const sql = db();
  const taken = await sql`SELECT 1 FROM users WHERE email = ${email}`;
  if (taken.length > 0) {
    await recordAttempt("sign_up", email, ip, false);
    return { ok: false, error: "email_taken" };
  }

  const id = randomUUID();
  const passwordHash = await hashPassword(input.password);
  // One statement: claim the invite and create the user together, so a code can
  // never be used twice and is never spent without an account being created.
  const rows = await sql`
    WITH invite AS (
      UPDATE invite_codes SET used_at = now(), used_by = ${id}
      WHERE code = ${code} AND used_at IS NULL AND expires_at > now()
        AND NOT EXISTS (SELECT 1 FROM users WHERE email = ${email})
      RETURNING code
    )
    INSERT INTO users (id, email, password_hash, full_name, access_level)
    SELECT ${id}, ${email}, ${passwordHash}, ${fullName}, 'staff' FROM invite
    RETURNING id, email, full_name, access_level`;

  const created = rows[0];
  await recordAttempt("sign_up", email, ip, Boolean(created));
  return created ? { ok: true, user: toUser(created) } : { ok: false, error: "invalid_invite" };
}

// ------------------------------------------------------------------ sessions

export async function createSession(userId: string): Promise<{ token: string; expires: Date }> {
  const token = newSessionToken();
  const expires = new Date(Date.now() + SESSION_DAYS * 24 * 60 * 60 * 1000);
  const sql = db();
  await sql`INSERT INTO sessions (id, user_id, expires_at)
    VALUES (${sha256(token)}, ${userId}, ${expires.toISOString()})`;
  await sql`UPDATE users SET last_sign_in_at = now() WHERE id = ${userId}`;
  return { token, expires };
}

export async function getUserForSession(token: string): Promise<User | null> {
  const rows = await db()`SELECT u.id, u.email, u.full_name, u.access_level
    FROM sessions s JOIN users u ON u.id = s.user_id
    WHERE s.id = ${sha256(token)} AND s.expires_at > now()`;
  return rows[0] ? toUser(rows[0]) : null;
}

export async function deleteSession(token: string): Promise<void> {
  await db()`DELETE FROM sessions WHERE id = ${sha256(token)}`;
}

// --------------------------------------------------------------------- admin

export type UserSummary = User & { lastSignInAt: string | null };

export async function listUsers(): Promise<UserSummary[]> {
  const rows = await db()`SELECT id, email, full_name, access_level, last_sign_in_at
    FROM users ORDER BY access_level = 'admin' DESC, full_name, email`;
  return rows.map((r) => ({
    ...toUser(r),
    lastSignInAt: r.last_sign_in_at ? new Date(String(r.last_sign_in_at)).toISOString() : null,
  }));
}

export type OpenInvite = { code: string; expiresAt: string };

export async function listOpenInvites(): Promise<OpenInvite[]> {
  const rows = await db()`SELECT code, expires_at FROM invite_codes
    WHERE used_at IS NULL AND expires_at > now() ORDER BY created_at DESC`;
  return rows.map((r) => ({
    code: String(r.code),
    expiresAt: new Date(String(r.expires_at)).toISOString(),
  }));
}

export async function createInvite(adminId: string): Promise<OpenInvite> {
  const expires = new Date(Date.now() + INVITE_DAYS * 24 * 60 * 60 * 1000);
  // Retry on the rare chance a code collides with an existing one.
  for (let attempt = 0; attempt < 5; attempt++) {
    const code = newInviteCode();
    const rows = await db()`INSERT INTO invite_codes (code, created_by, expires_at)
      VALUES (${code}, ${adminId}, ${expires.toISOString()})
      ON CONFLICT (code) DO NOTHING RETURNING code`;
    if (rows.length) return { code, expiresAt: expires.toISOString() };
  }
  throw new Error("Could not generate a unique invite code");
}

/** Sets a new random password and signs the user out everywhere.
 *  Returns the password so the Admin can pass it on; it is not stored in clear. */
export async function resetPassword(userId: string): Promise<string | null> {
  const password = newTemporaryPassword();
  const passwordHash = await hashPassword(password);
  const sql = db();
  const rows = await sql`UPDATE users SET password_hash = ${passwordHash}
    WHERE id = ${userId} RETURNING id`;
  if (!rows.length) return null;
  await sql`DELETE FROM sessions WHERE user_id = ${userId}`;
  return password;
}
