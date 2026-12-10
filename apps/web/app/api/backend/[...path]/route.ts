import { type NextRequest } from "next/server";

import { getCurrentUser } from "@/lib/auth/session";
import { BackendNotConfigured, backendHeaders, backendUrl } from "@/lib/backend";

/** Forwards a browser request to the Cloud Run backend with the shared secret and
 *  the signed-in user attached. The browser never talks to Cloud Run directly. */
async function forward(request: NextRequest, ctx: RouteContext<"/api/backend/[...path]">) {
  const user = await getCurrentUser();
  if (!user) return Response.json({ detail: "Unauthorized" }, { status: 401 });

  const { path } = await ctx.params;
  let target: URL;
  try {
    target = backendUrl(path.map(encodeURIComponent).join("/"));
  } catch (e) {
    if (e instanceof BackendNotConfigured) return Response.json({ detail: e.message }, { status: 500 });
    throw e;
  }
  target.search = request.nextUrl.search;

  const headers = backendHeaders(user);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);

  const hasBody = !["GET", "HEAD"].includes(request.method);
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      cache: "no-store",
    });
    return new Response(upstream.body, {
      status: upstream.status,
      headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ detail: "Backend unreachable" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT, forward as PATCH, forward as DELETE };
