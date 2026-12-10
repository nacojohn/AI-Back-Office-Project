import "server-only";

import { createHash, randomBytes, randomInt } from "node:crypto";

import { hash, verify } from "@node-rs/argon2";

export const PASSWORD_MIN_LENGTH = 14; // IT-03, Section 2

export function hashPassword(password: string): Promise<string> {
  return hash(password); // argon2id with the library's recommended parameters
}

export async function verifyPassword(stored: string, password: string): Promise<boolean> {
  try {
    return await verify(stored, password);
  } catch {
    return false;
  }
}

/** A valid hash of a random password, used to spend the same time on unknown emails. */
let dummyHash: Promise<string> | null = null;
export function getDummyHash(): Promise<string> {
  dummyHash ??= hashPassword(randomBytes(16).toString("hex"));
  return dummyHash;
}

/** Opaque session token for the cookie. Only its SHA-256 is stored. */
export function newSessionToken(): string {
  return randomBytes(32).toString("base64url");
}

export function sha256(value: string): string {
  return createHash("sha256").update(value).digest("hex");
}

// No 0/O or 1/I/L, so codes and temporary passwords are easy to read aloud.
const ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";

function randomChars(n: number, alphabet = ALPHABET): string {
  let out = "";
  for (let i = 0; i < n; i++) out += alphabet[randomInt(alphabet.length)];
  return out;
}

/** e.g. KLS-7Q4M-2026 */
export function newInviteCode(now = new Date()): string {
  return `KLS-${randomChars(4)}-${now.getUTCFullYear()}`;
}

/** 20 characters in groups, e.g. HX7Q-M2KD-9TRV-WNBF-3CPA */
export function newTemporaryPassword(): string {
  const lower = ALPHABET + ALPHABET.toLowerCase().replace(/[^a-z]/g, "");
  return Array.from({ length: 5 }, () => randomChars(4, lower)).join("-");
}
