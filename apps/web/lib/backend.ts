import "server-only";

import type { User } from "@/lib/auth/core";

export class BackendNotConfigured extends Error {}

/** The FastAPI URL for a path such as "qbo/status", with the query kept. */
export function backendUrl(path: string): URL {
  const backend = process.env.BACKEND_URL;
  if (!backend || !process.env.INTERNAL_SECRET) throw new BackendNotConfigured("Backend is not configured");
  return new URL(path, backend.endsWith("/") ? backend : `${backend}/`);
}

/** Headers FastAPI trusts: the shared secret and the signed-in user, never what the browser sent. */
export function backendHeaders(user: User): Headers {
  return new Headers({
    "X-Internal-Secret": process.env.INTERNAL_SECRET ?? "",
    "X-User-Id": user.id,
    "X-User-Access": user.access,
  });
}

/** A server-side call to FastAPI on behalf of `user`. JSON bodies only. */
export async function callBackend(
  user: User,
  path: string,
  init: { method?: string; json?: unknown } = {},
): Promise<Response> {
  const headers = backendHeaders(user);
  if (init.json !== undefined) headers.set("content-type", "application/json");
  return fetch(backendUrl(path), {
    method: init.method ?? "GET",
    headers,
    body: init.json === undefined ? undefined : JSON.stringify(init.json),
    cache: "no-store",
  });
}
