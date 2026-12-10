import { timingSafeEqual } from "node:crypto";

import { NextResponse, type NextRequest } from "next/server";

import { getCurrentUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import { STATE_COOKIE, STATE_COOKIE_PATH, type ConnectResult } from "@/lib/qbo";

function sameState(a: string, b: string): boolean {
  const x = Buffer.from(a);
  const y = Buffer.from(b);
  return x.length === y.length && timingSafeEqual(x, y);
}

/** Intuit's redirect after the Admin signs in (QBO_REDIRECT_URI). The state must match
 *  the cookie set by /api/qbo/connect in this browser; then FastAPI swaps the code for
 *  tokens and stores them. The code never reaches the browser's page. */
export async function GET(request: NextRequest) {
  const user = await getCurrentUser();
  if (!user) return NextResponse.redirect(new URL("/", request.url));
  if (user.access !== "admin") return NextResponse.redirect(new URL("/overview", request.url));

  const done = (result: ConnectResult) => {
    const response = NextResponse.redirect(new URL(`/admin?qbo=${result}`, request.url));
    response.cookies.delete({ name: STATE_COOKIE, path: STATE_COOKIE_PATH });
    return response;
  };

  const params = request.nextUrl.searchParams;
  const expected = request.cookies.get(STATE_COOKIE)?.value;
  const state = params.get("state");
  if (!expected || !state || !sameState(state, expected)) return done("expired");
  if (params.get("error")) return done("denied");

  const code = params.get("code");
  const realmId = params.get("realmId");
  if (!code || !realmId) return done("failed");

  try {
    const res = await callBackend(user, "qbo/connect", {
      method: "POST",
      json: { code, realm_id: realmId },
    });
    if (res.status === 503) return done("not-configured");
    if (!res.ok) return done("failed");
    const body = (await res.json()) as { setup?: { ok?: boolean } };
    return done(body.setup?.ok ? "connected" : "setup-failed");
  } catch {
    return done("failed");
  }
}
