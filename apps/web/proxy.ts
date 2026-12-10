import { NextResponse, type NextRequest } from "next/server";

/** Optimistic check only: no session cookie means no access to signed-in pages.
 *  The real check (cookie matches a live session in the database) runs in the
 *  (app) layout, in every Server Action and in the backend proxy route. */
export function proxy(request: NextRequest) {
  if (!request.cookies.has("bo_session")) {
    return NextResponse.redirect(new URL("/", request.url));
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/overview", "/transactions", "/flags", "/upload", "/admin"],
};
