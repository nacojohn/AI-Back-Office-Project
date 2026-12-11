/** The Transactions page and the QuickBooks sync (docs/upload.md, batch 2f). */
import { describe, expect, it, vi } from "vitest";

import {
  backendPath,
  getSyncJob,
  isFiltered,
  pageHref,
  parseFilters,
  rangeDates,
  ruleLabel,
  startSync,
  syncedLabel,
  type SyncJob,
} from "@/lib/transactions";

const TODAY = new Date("2026-12-10T15:00:00Z");

const JOB: SyncJob = {
  id: "00000000-0000-4000-8000-000000000002",
  status: "running",
  progress_done: 0,
  progress_total: 0,
  message: "Reading changes from QuickBooks",
  result: {},
  created_at: "2026-12-10T15:00:00+00:00",
  updated_at: "2026-12-10T15:00:01+00:00",
};

describe("filters", () => {
  it("reads the URL and falls back to defaults", () => {
    expect(parseFilters({})).toEqual({ q: "", type: "", range: "all", flagged: false, page: 1 });
    expect(parseFilters({ q: " midwest ", type: "Expense", range: "30d", flagged: "1", page: "3" })).toEqual({
      q: "midwest",
      type: "Expense",
      range: "30d",
      flagged: true,
      page: 3,
    });
    expect(parseFilters({ type: "Purchase", range: "forever", page: "-2", flagged: "yes" })).toEqual({
      q: "",
      type: "",
      range: "all",
      flagged: false,
      page: 1,
    });
    expect(parseFilters({ q: ["a", "b"], page: "x" })).toMatchObject({ q: "a", page: 1 });
  });

  it("turns a range into dates", () => {
    expect(rangeDates("all", TODAY)).toEqual({});
    expect(rangeDates("30d", TODAY)).toEqual({ from: "2026-11-11", to: "2026-12-10" });
    expect(rangeDates("month", TODAY)).toEqual({ from: "2026-12-01", to: "2026-12-10" });
    expect(rangeDates("12m", TODAY)).toEqual({ from: "2025-12-10", to: "2026-12-10" });
  });

  it("asks the backend for one page", () => {
    expect(backendPath(parseFilters({}), TODAY)).toBe("transactions?page=1&page_size=50");
    const f = parseFilters({ q: "INV 10", type: "Invoice", range: "month", flagged: "1", page: "2" });
    expect(backendPath(f, TODAY)).toBe(
      "transactions?q=INV+10&type=Invoice&date_from=2026-12-01&date_to=2026-12-10&flagged=true&page=2&page_size=50",
    );
  });

  it("links to other pages with the same filters", () => {
    const f = parseFilters({ q: "midwest", range: "12m" });
    expect(pageHref(f, 2)).toBe("/transactions?q=midwest&range=12m&page=2");
    expect(pageHref(parseFilters({}), 1)).toBe("/transactions");
    expect(isFiltered(f)).toBe(true);
    expect(isFiltered(parseFilters({ page: "4" }))).toBe(false);
  });
});

describe("labels", () => {
  it("names rules and sync times", () => {
    expect(ruleLabel("weekend_payment")).toBe("Weekend payment");
    expect(syncedLabel(null, TODAY)).toBe("never synced");
    expect(syncedLabel("2026-12-10T14:59:40Z", TODAY)).toBe("synced just now");
    expect(syncedLabel("2026-12-10T14:56:00Z", TODAY)).toBe("synced 4 min ago");
    expect(syncedLabel("2026-12-10T12:00:00Z", TODAY)).toBe("synced 3 h ago");
    expect(syncedLabel("2026-12-08T16:10:00Z", TODAY)).toBe("synced Dec 8, 4:10 PM UTC");
  });
});

describe("startSync", () => {
  it("starts a sync of changes, or a full load", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB, { status: 202 }));
    expect(await startSync(false, fetchFn)).toEqual({ ok: true, job: JOB });
    await startSync(true, fetchFn);
    expect(fetchFn.mock.calls.map(([u, init]) => [String(u), init?.method])).toEqual([
      ["/api/backend/sync", "POST"],
      ["/api/backend/sync?full=true", "POST"],
    ]);
  });

  it("shows the backend's reason, or a plain one", async () => {
    const busy = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "A reset is running. Wait for it to finish." }, { status: 409 }),
    );
    expect(await startSync(false, busy)).toEqual({ ok: false, error: "A reset is running. Wait for it to finish." });
    const signedOut = vi.fn<typeof fetch>(async () => new Response("", { status: 401 }));
    expect(await startSync(false, signedOut)).toEqual({ ok: false, error: "Your session ended. Sign in again." });
    const broken = vi.fn<typeof fetch>(async () => new Response("", { status: 500 }));
    expect(await startSync(false, broken)).toEqual({ ok: false, error: "Starting the sync failed (error 500). Try again." });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await startSync(false, offline)).toMatchObject({ ok: false, error: expect.stringMatching(/Could not reach/) });
  });
});

describe("sync progress", () => {
  it("reads one sync or the latest", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB));
    await getSyncJob(JOB.id, fetchFn);
    await getSyncJob(undefined, fetchFn);
    expect(fetchFn.mock.calls.map(([u]) => String(u))).toEqual([
      `/api/backend/sync/jobs/${JOB.id}`,
      "/api/backend/sync/jobs/latest",
    ]);
    const failing = vi.fn<typeof fetch>(async () => new Response("", { status: 502 }));
    await expect(getSyncJob(undefined, failing)).rejects.toThrow("error 502");
  });
});
