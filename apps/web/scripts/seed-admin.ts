/**
 * Create the Admin account, or reset an existing account to Admin with a new
 * password. The roadmap seeds the Admin by hand; there is no Admin sign-up.
 *
 *   npm run seed:admin -w @back-office/web -- --email you@example.com --name "Your Name"
 *
 * The password comes from ADMIN_PASSWORD if set, otherwise a random one is
 * generated and printed once. Reads DATABASE_URL from apps/web/.env.
 */
import { randomBytes } from "node:crypto";
import { parseArgs } from "node:util";

import { neon } from "@neondatabase/serverless";
import { hash } from "@node-rs/argon2";

const { values } = parseArgs({
  options: { email: { type: "string" }, name: { type: "string" } },
});

const email = values.email?.trim().toLowerCase();
const name = values.name?.trim() ?? "";
if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
  console.error('Usage: npm run seed:admin -- --email you@example.com --name "Your Name"');
  process.exit(1);
}
if (!process.env.DATABASE_URL) {
  console.error("DATABASE_URL is not set (expected in apps/web/.env).");
  process.exit(1);
}

const provided = process.env.ADMIN_PASSWORD;
if (provided && provided.length < 14) {
  console.error("ADMIN_PASSWORD must be at least 14 characters (IT-03, Section 2).");
  process.exit(1);
}
const password = provided ?? randomBytes(15).toString("base64url");

const sql = neon(process.env.DATABASE_URL);
const passwordHash = await hash(password);
const rows = await sql`
  INSERT INTO users (email, password_hash, full_name, access_level)
  VALUES (${email}, ${passwordHash}, ${name}, 'admin')
  ON CONFLICT (email) DO UPDATE
    SET password_hash = EXCLUDED.password_hash,
        access_level = 'admin',
        full_name = CASE WHEN EXCLUDED.full_name = '' THEN users.full_name ELSE EXCLUDED.full_name END
  RETURNING (xmax = 0) AS created`;
await sql`DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE email = ${email})`;

console.log(`${rows[0]?.created ? "Created" : "Updated"} Admin account ${email}.`);
if (!provided) console.log(`Password (shown once, store it safely): ${password}`);
