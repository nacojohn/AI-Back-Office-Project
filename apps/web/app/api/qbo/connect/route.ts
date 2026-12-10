import { randomBytes } from "node:crypto";

import { NextResponse, type NextRequest } from "next/server";

import { getCurrentUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import { STATE_COOKIE, STATE_COOKIE_PATH, STATE_MAX_AGE, type ConnectResult } from "@/lib/qbo";

const INTUIT = "https://appcenter.intuit.com/";

/** Starts "Connect QuickBooks": makes the OAuth state, keeps it in an http-only cookie
 *  and sends the Admin to Intuit. Intuit comes back to /api/qbo/callback. */
export async function GET(request: NextRequest) {
  const user = await getCurrentUser();
  if (!user) return NextResponse.redirect(new URL("/", request.url));
  if (user.access !== "admin") return NextResponse.redirect(new URL("/overview", request.url));

  const back = (result: ConnectResult) => NextResponse.redirect(new URL(`/admin?qbo=${result}`, request.url));
  const state = randomBytes(32).toString("base64url");
  let url: unknown;
  try {
    const res = await callBackend(user, `qbo/authorize?state=${state}`);
    if (res.status === 503) return back("not-configured");
    if (!res.ok) return back("failed");
    url = ((await res.json()) as { url?: unknown }).url;
  } catch {
    return back("failed");
  }
  if (typeof url !== "string" || !url.startsWith(INTUIT)) return back("failed");

  const response = NextResponse.redirect(url);
  response.cookies.set(STATE_COOKIE, state, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax", // sent on Intuit's top-level redirect back
    path: STATE_COOKIE_PATH,
    maxAge: STATE_MAX_AGE,
  });
  return response;
}
