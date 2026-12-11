/** The flags inbox and the full scan (docs/detection.md, batch 3c). */
import { describe, expect, it, vi } from "vitest";

import {
  canDismiss,
  formatDay,
  getScanJob,
  inboxHref,
  listPath,
  parseInbox,
  recordLabel,
  recordLines,
  reviewFlag,
  severityLine,
  startScan,
  type FlagRecord,
  type ScanJob,
} from "@/lib/flags";

const ID = "6f1c2d3e-4b5a-4c6d-8e7f-001122334455";

const JOB: ScanJob = {
  id: "00000000-0000-4000-8000-000000000003",
  status: "queued",
  progress_done: 0,
  progress_total: 2,
  message: "Waiting to start",
  result: {},
  created_at: "2026-12-11T15:00:00+00:00",
  updated_at: "2026-12-11T15:00:00+00:00",
};

function respond(status: number, body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }));
}

describe("the inbox URL", () => {
  it("reads status, flag and page, falling back to open", () => {
    expect(parseInbox({})).toEqual({ status: "open", id: null, page: 1 });
    expect(parseInbox({ status: "dismissed", id: ID, page: "2" })).toEqual({ status: "dismissed", id: ID, page: 2 });
    expect(parseInbox({ status: "closed", id: "../admin", page: "-1" })).toEqual({ status: "open", id: null, page: 1 });
    expect(parseInbox({ status: ["confirmed", "open"], id: [ID] })).toMatchObject({ status: "confirmed", id: ID });
  });

  it("asks the backend for one status's page", () => {
    expect(listPath({ status: "open", id: null, page: 1 })).toBe("flags?status=open&page=1&page_size=50");
    expect(listPath({ status: "confirmed", id: ID, page: 3 }, 10)).toBe("flags?status=confirmed&page=3&page_size=10");
  });

  it("links to a status, a page and a flag", () => {
    expect(inboxHref("open")).toBe("/flags");
    expect(inboxHref("open", ID)).toBe(`/flags?id=${ID}`);
    expect(inboxHref("dismissed", null, 2)).toBe("/flags?status=dismissed&page=2");
  });
});

describe("cards", () => {
  const bill: FlagRecord = {
    qbo_type: "Bill",
    qbo_id: "2",
    type: "Bill",
    found: true,
    txn_id: "KL-001842",
    ref_no: "MPP-88412-A",
    date: "2026-11-06",
    party: "Midwest Paper Products",
    category: "Inventory Purchases",
    amount: "4250.00",
    entered_by: "Luis Ortega",
    approved_by: ["Adaeze Okafor", "Daniel Whitaker"],
    state: "Unpaid · due Jan 6, 2027",
  };

  it("formats dates", () => {
    expect(formatDay("2026-11-06")).toBe("Nov 6, 2026");
    expect(formatDay("2026-12-11T15:00:00+00:00")).toBe("Dec 11, 2026");
    expect(formatDay(null)).toBe("");
  });

  it("describes a record", () => {
    expect(recordLabel(bill)).toBe("Bill MPP-88412-A");
    expect(recordLines(bill)).toEqual([
      "Nov 6, 2026 · $4,250.00",
      "Midwest Paper Products · Inventory Purchases",
      "Entered by Luis Ortega",
      "Approved by Adaeze Okafor and Daniel Whitaker",
      "KL-001842",
    ]);
  });

  it("says when nobody approved, and when a record is gone", () => {
    const pay = { ...bill, type: "BillPayment", ref_no: null, category: null, approved_by: [] };
    expect(recordLabel(pay)).toBe("BillPayment KL-001842");
    expect(recordLines(pay)).toContain("Approved by: none recorded");
    const invoice = { ...bill, type: "Invoice", approved_by: [] };
    expect(recordLines(invoice).some((l) => l.startsWith("Approved"))).toBe(false);
    const gone: FlagRecord = { qbo_type: "Bill", qbo_id: "99", type: "Bill", found: false, txn_id: "KL-99" };
    expect(recordLabel(gone)).toBe("Bill KL-99");
    expect(recordLines(gone)).toEqual(["No longer in the cached copy of QuickBooks"]);
  });

  it("counts open flags by severity", () => {
    expect(severityLine({ high: 2, medium: 5, low: 9 })).toBe("2 High · 5 Medium · 9 Low");
    expect(severityLine({ high: 0, medium: 1, low: 0 })).toBe("1 Medium");
    expect(severityLine({ high: 0, medium: 0, low: 0 })).toBe("None open");
  });
});

describe("reviewing", () => {
  it("sends the action and the trimmed note", async () => {
    const fetchFn = respond(200, { id: ID, status: "confirmed" });
    const result = await reviewFlag(ID, "confirm", "  Called the vendor  ", fetchFn);
    expect(result).toMatchObject({ ok: true, flag: { status: "confirmed" } });
    const [url, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`/api/backend/flags/${ID}/review`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ action: "confirm", note: "Called the vendor" });
  });

  it("needs a reason to dismiss, before asking the server", async () => {
    const fetchFn = respond(200, {});
    expect(await reviewFlag(ID, "dismiss", "   ", fetchFn)).toEqual({
      ok: false,
      error: "Give a reason for dismissing the flag.",
    });
    expect(await reviewFlag(ID, "confirm", "x".repeat(1001), fetchFn)).toMatchObject({ ok: false });
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("reopens without a note", async () => {
    const fetchFn = respond(200, { id: ID, status: "open" });
    await reviewFlag(ID, "reopen", "leftover text", fetchFn);
    const [, init] = fetchFn.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toEqual({ action: "reopen", note: "" });
  });

  it("explains refusals", async () => {
    expect(await reviewFlag(ID, "dismiss", "ok", respond(422, { detail: "Give a reason." }))).toEqual({
      ok: false,
      error: "Give a reason.",
    });
    expect(await reviewFlag(ID, "confirm", "", respond(404, { detail: [] }))).toEqual({
      ok: false,
      error: "This flag no longer exists. Reload the page.",
    });
    expect(await reviewFlag(ID, "confirm", "", respond(401, {}))).toEqual({
      ok: false,
      error: "Your session ended. Sign in again.",
    });
    const offline = vi.fn(async () => {
      throw new TypeError("network");
    });
    expect(await reviewFlag(ID, "confirm", "", offline)).toMatchObject({ ok: false, error: expect.stringContaining("server") });
  });
});

describe("the scan", () => {
  it("starts and reports progress", async () => {
    const start = respond(202, JOB);
    expect(await startScan(start)).toEqual({ ok: true, job: JOB });
    expect(start.mock.calls[0]).toEqual(["/api/backend/scan", { method: "POST" }]);

    const poll = respond(200, { ...JOB, status: "done" });
    expect((await getScanJob(JOB.id, poll))?.status).toBe("done");
    expect((poll.mock.calls[0] as unknown[])[0]).toBe(`/api/backend/scan/jobs/${JOB.id}`);
    const latest = respond(200, null);
    expect(await getScanJob(undefined, latest)).toBeNull();
    expect((latest.mock.calls[0] as unknown[])[0]).toBe("/api/backend/scan/jobs/latest");
    await expect(getScanJob(JOB.id, respond(500, {}))).rejects.toThrow("error 500");
  });

  it("explains a refused scan", async () => {
    expect(await startScan(respond(409, { detail: "A sync is already running. Wait for it to finish." }))).toEqual({
      ok: false,
      error: "A sync is already running. Wait for it to finish.",
    });
    expect(await startScan(respond(502, {}))).toEqual({ ok: false, error: "Starting the scan failed (error 502). Try again." });
  });
});

describe("who dismisses", () => {
  it("leaves High flags to an Admin, for the Controller (FIN-10, Section 5)", () => {
    expect(canDismiss("high", "admin")).toBe(true);
    expect(canDismiss("high", "staff")).toBe(false);
    expect(canDismiss("medium", "staff")).toBe(true);
    expect(canDismiss("low", "staff")).toBe(true);
  });

  it("shows the server's refusal", async () => {
    const detail = "Only an Admin can dismiss a High flag: FIN-10, Section 5 leaves it to the Controller.";
    expect(await reviewFlag(ID, "dismiss", "fine", respond(403, { detail }))).toEqual({ ok: false, error: detail });
  });
});
