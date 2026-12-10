/**
 * "Connect QuickBooks" (docs/upload.md, batch 2b): only an Admin starts it, the OAuth
 * state must come back to the same browser, and the code goes to FastAPI, never the page.
 */
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { User } from "@/lib/auth/core";
import { STATE_COOKIE } from "@/lib/qbo";

const state = vi.hoisted(() => ({ user: null as User | null }));
vi.mock("@/lib/auth/session", () => ({ getCurrentUser: async () => state.user }));

const connect = await import("@/app/api/qbo/connect/route");
const callback = await import("@/app/api/qbo/callback/route");

const ADMIN: User = { id: "a0000000-0000-4000-8000-000000000001", email: "admin@test.invalid", fullName: "Test Admin", access: "admin" };
const STAFF: User = { ...ADMIN, id: "s0000000-0000-4000-8000-000000000002", access: "staff" };
const INTUIT_URL = "https://appcenter.intuit.com/connect/oauth2?client_id=x&state=";
const STATE = "Zm9vYmFyYmF6cXV4cXV1eGNvcmdlZ3JhdWx0Z2FycGx5d2FsZG8";

const fetchMock = vi.fn<typeof fetch>();

function get(path: string, cookie?: string) {
  return new NextRequest(`http://localhost:3000${path}`, { headers: cookie ? { cookie } : {} });
}

function location(res: Response) {
  return res.headers.get("location") ?? "";
}

beforeEach(() => {
  state.user = ADMIN;
  vi.stubEnv("BACKEND_URL", "https://api.test");
  vi.stubEnv("INTERNAL_SECRET", "test-internal-secret");
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("connect", () => {
  it("sends the Admin to Intuit with a fresh state kept in an http-only cookie", async () => {
    fetchMock.mockImplementation(async (url) => {
      const s = new URL(String(url)).searchParams.get("state");
      return Response.json({ url: INTUIT_URL + s });
    });
    const res = await connect.GET(get("/api/qbo/connect"));
    const [target, init] = fetchMock.mock.calls[0];
    expect(String(target)).toMatch(/^https:\/\/api\.test\/qbo\/authorize\?state=[\w-]{43}$/);
    expect(new Headers(init!.headers).get("X-User-Access")).toBe("admin");

    const sent = new URL(String(target)).searchParams.get("state")!;
    expect(location(res)).toBe(INTUIT_URL + sent);
    const cookie = res.headers.get("set-cookie")!;
    expect(cookie).toContain(`${STATE_COOKIE}=${sent}`);
    expect(cookie).toMatch(/HttpOnly/i);
    expect(cookie).toMatch(/Path=\/api\/qbo/);
    expect(cookie).toMatch(/SameSite=lax/i);
  });

  it("refuses Staff and signed-out users without calling the backend", async () => {
    state.user = STAFF;
    expect(location(await connect.GET(get("/api/qbo/connect")))).toBe("http://localhost:3000/overview");
    state.user = null;
    expect(location(await connect.GET(get("/api/qbo/connect")))).toBe("http://localhost:3000/");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("goes nowhere but Intuit", async () => {
    fetchMock.mockResolvedValue(Response.json({ url: "https://evil.test/connect" }));
    expect(location(await connect.GET(get("/api/qbo/connect")))).toBe("http://localhost:3000/admin?qbo=failed");
  });

  it("says when the server has no QuickBooks keys", async () => {
    fetchMock.mockResolvedValue(Response.json({ detail: "missing" }, { status: 503 }));
    expect(location(await connect.GET(get("/api/qbo/connect")))).toContain("qbo=not-configured");
  });
});

describe("callback", () => {
  const query = `?code=the-code&realmId=9341453050071234&state=${STATE}`;

  it("passes the code to FastAPI when the state matches, then clears the cookie", async () => {
    fetchMock.mockResolvedValue(Response.json({ connected: true, setup: { ok: true, created: [] } }));
    const res = await callback.GET(get(`/api/qbo/callback${query}`, `${STATE_COOKIE}=${STATE}`));
    expect(location(res)).toBe("http://localhost:3000/admin?qbo=connected");
    const [target, init] = fetchMock.mock.calls[0];
    expect(String(target)).toBe("https://api.test/qbo/connect");
    expect(init!.method).toBe("POST");
    expect(JSON.parse(String(init!.body))).toEqual({ code: "the-code", realm_id: "9341453050071234" });
    expect(res.headers.get("set-cookie")).toMatch(new RegExp(`${STATE_COOKIE}=;`));
  });

  it("refuses a missing or different state", async () => {
    for (const cookie of [undefined, `${STATE_COOKIE}=${STATE.slice(1)}x`]) {
      const res = await callback.GET(get(`/api/qbo/callback${query}`, cookie));
      expect(location(res)).toBe("http://localhost:3000/admin?qbo=expired");
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuses Staff even with a matching state", async () => {
    state.user = STAFF;
    const res = await callback.GET(get(`/api/qbo/callback${query}`, `${STATE_COOKIE}=${STATE}`));
    expect(location(res)).toBe("http://localhost:3000/overview");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reports a declined sign-in and a failed setup", async () => {
    const denied = await callback.GET(
      get(`/api/qbo/callback?error=access_denied&state=${STATE}`, `${STATE_COOKIE}=${STATE}`),
    );
    expect(location(denied)).toContain("qbo=denied");

    fetchMock.mockResolvedValue(Response.json({ connected: true, setup: { ok: false, error: "x" } }));
    const partial = await callback.GET(get(`/api/qbo/callback${query}`, `${STATE_COOKIE}=${STATE}`));
    expect(location(partial)).toContain("qbo=setup-failed");

    fetchMock.mockResolvedValue(Response.json({ detail: "bad code" }, { status: 400 }));
    const failed = await callback.GET(get(`/api/qbo/callback${query}`, `${STATE_COOKIE}=${STATE}`));
    expect(location(failed)).toContain("qbo=failed");
  });
});
