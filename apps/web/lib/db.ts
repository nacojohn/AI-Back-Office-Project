import "server-only";

import { neon, type NeonQueryFunction } from "@neondatabase/serverless";

let client: NeonQueryFunction<false, false> | null = null;

/** Neon over HTTP: pure JavaScript, works on Vercel and on locked-down Windows.
 *  Next.js only touches the `users`, `sessions`, `invite_codes` and
 *  `auth_attempts` tables; Alembic in services/api owns the schema. */
export function db(): NeonQueryFunction<false, false> {
  if (!client) {
    const url = process.env.DATABASE_URL;
    if (!url) throw new Error("DATABASE_URL is not set");
    client = neon(url);
  }
  return client;
}
