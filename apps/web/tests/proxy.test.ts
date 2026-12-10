/**
 * The /api/backend proxy: the only path from the browser to FastAPI. It must attach the
 * shared secret and the signed-in user itself, and never pass on what the browser claims.
 */
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { User } from "@/lib/auth/core";

const state = vi.hoisted(() => ({ user: null as User | null }));

vi.mock("@/lib/auth/session", () => ({ getCurrentUser: async () => state.user }));

const route = await import("@/app/api/backend/[...path]/route");

const BACKEND = "https://api.test";
const SECRET = "test-internal-secret";
const STAFF: User = { id: "s0000000-0000-4000-8000-000000000002", email: "staff@test.invalid", fullName: "Test Staff", access: "staff" };

const fetchMock = vi.fn<typeof fetch>();

function call(method: string, path: string[], init: { headers?: Record<string, string>; body?: string; query?: string } = {}) {
  const url = `http://localhost/api/backend/${path.map(encodeURIComponent).join("/")}${init.query ?? ""}`;
  const request = new NextRequest(url, { method, headers: init.headers, body: init.body });
  const ctx = { params: Promise.resolve({ path }) } as Parameters<typeof route.GET>[1];
  const handler = route[method as "GET" | "POST"];
  return handler(request, ctx);
}

function forwarded() {
  expect(fetchMock).toHaveBeenCalledTimes(1);
  const [target, init] = fetchMock.mock.calls[0];
  return { url: new URL(String(target)), init: init!, headers: new Headers(init!.headers) };
}

beforeEach(() => {
  state.user = STAFF;
  vi.stubEnv("BACKEND_URL", BACKEND);
  vi.stubEnv("INTERNAL_SECRET", SECRET);
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(Response.json({ ok: true }, { status: 201 }));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("backend proxy", () => {
  it("refuses a signed-out caller without calling the backend", async () => {
    state.user = null;
    const res = await call("GET", ["whoami"]);
    expect(res.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("adds the secret and the signed-in user, overriding what the browser sent", async () => {
    await call("GET", ["whoami"], {
      headers: {
        "X-Internal-Secret": "guessed",
        "X-User-Id": "a0000000-0000-4000-8000-000000000001",
        "X-User-Access": "admin",
        cookie: "bo_session=abc",
        authorization: "Bearer stolen",
      },
    });
    const { headers } = forwarded();
    expect(headers.get("X-Internal-Secret")).toBe(SECRET);
    expect(headers.get("X-User-Id")).toBe(STAFF.id);
    expect(headers.get("X-User-Access")).toBe("staff");
    expect(headers.get("cookie")).toBeNull();
    expect(headers.get("authorization")).toBeNull();
  });

  it("forwards method, path, query, body and content type, and returns the backend's status", async () => {
    const res = await call("POST", ["uploads", "preview"], {
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ rows: 3 }),
      query: "?dry=1",
    });
    const { url, init, headers } = forwarded();
    expect(url.href).toBe(`${BACKEND}/uploads/preview?dry=1`);
    expect(init.method).toBe("POST");
    expect(headers.get("content-type")).toBe("application/json");
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe('{"rows":3}');
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ ok: true });
  });

  it("never leaves the backend host, whatever the path segments", async () => {
    for (const path of [["https:", "", "evil.test"], ["", "evil.test"], ["..", "..", "x"], ["a/b", "?q=1"]]) {
      fetchMock.mockClear();
      await call("GET", path);
      const { url } = forwarded();
      expect(url.origin).toBe(BACKEND);
      expect(url.search).toBe("");
    }
  });

  it("answers 500 when the backend is not configured", async () => {
    vi.stubEnv("INTERNAL_SECRET", "");
    const res = await call("GET", ["whoami"]);
    expect(res.status).toBe(500);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("answers 502 when the backend is unreachable", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const res = await call("GET", ["whoami"]);
    expect(res.status).toBe(502);
  });
});
