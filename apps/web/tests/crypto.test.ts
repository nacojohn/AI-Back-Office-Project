import { describe, expect, it } from "vitest";

import {
  hashPassword,
  newInviteCode,
  newSessionToken,
  newTemporaryPassword,
  sha256,
  verifyPassword,
} from "@/lib/auth/crypto";

describe("passwords", () => {
  it("hashes with argon2id and verifies", async () => {
    const h = await hashPassword("correct-horse-battery-lamp");
    expect(h.startsWith("$argon2id$")).toBe(true);
    expect(await verifyPassword(h, "correct-horse-battery-lamp")).toBe(true);
    expect(await verifyPassword(h, "wrong-password-entirely")).toBe(false);
  });

  it("treats a malformed stored hash as a failed match", async () => {
    expect(await verifyPassword("not-a-hash", "anything")).toBe(false);
  });
});

describe("tokens and codes", () => {
  it("makes unguessable session tokens and stores only their hash", () => {
    const t = newSessionToken();
    expect(t.length).toBeGreaterThanOrEqual(43);
    expect(newSessionToken()).not.toBe(t);
    expect(sha256(t)).toMatch(/^[0-9a-f]{64}$/);
  });

  it("formats invite codes like KLS-7Q4M-2026", () => {
    expect(newInviteCode(new Date("2026-12-10"))).toMatch(/^KLS-[A-HJ-NP-Z2-9]{4}-2026$/);
  });

  it("makes temporary passwords long enough for the policy", () => {
    const p = newTemporaryPassword();
    expect(p).toMatch(/^([A-Za-z2-9]{4}-){4}[A-Za-z2-9]{4}$/);
    expect(p.length).toBeGreaterThanOrEqual(14);
  });
});
