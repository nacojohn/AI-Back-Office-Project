/** The flags inbox and the full scan (docs/detection.md, batch 3c). */
import { describe, expect, it, vi } from "vitest";

import {
  canDismiss,
  draftFollowUp,
  emailText,
  explainFlag,
  formatDay,
  getScanJob,
  inboxHref,
  listPath,
  mailtoHref,
  parseInbox,
  recordLabel,
  recordLines,
  reviewFlag,
  severityLine,
  startScan,
  writerName,
  type Explanation,
  type FollowUp,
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

describe("the explanation (docs/sop-links.md, 5a)", () => {
  const EXPLANATION: Explanation = {
    text: "The same bill twice [FIN-02 §2].",
    steps: [{ text: "Compare the two bills.", cite: "FIN-03 §2" }],
    sources: [{ tag: "FIN-02 §2", code: "FIN-02", title: "FIN-02 Bills", section: "Section 2: Entering", link: null }],
    model: "claude-haiku-5-5",
    written_at: "2026-12-11T15:00:00+00:00",
    current: true,
  };

  const stream = (...events: object[]) =>
    new Response(events.map((e) => JSON.stringify(e) + "\n").join(""), {
      headers: { "content-type": "application/x-ndjson" },
    });

  it("asks for the cached one, or a new one when asked again", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => stream({ type: "done", explanation: EXPLANATION }));
    expect(await explainFlag(ID, false, undefined, fetchFn)).toEqual({ ok: true, explanation: EXPLANATION });
    await explainFlag(ID, true, undefined, fetchFn);
    expect(fetchFn.mock.calls.map(([url, init]) => [url, init?.method])).toEqual([
      [`/api/backend/flags/${ID}/explanation`, "POST"],
      [`/api/backend/flags/${ID}/explanation?again=true`, "POST"],
    ]);
  });

  it("reports each step as it is written", async () => {
    const steps = [
      { type: "sections", sources: EXPLANATION.sources },
      { type: "writing", model: "gemini-3.5-flash" },
      { type: "failed", model: "gemini-3.5-flash", message: "Gemini's free tier is busy." },
      { type: "writing", model: "claude-haiku-5-5" },
      { type: "done", explanation: EXPLANATION },
    ];
    // Split mid-line, as a network might.
    const text = steps.map((e) => JSON.stringify(e) + "\n").join("");
    const body = new ReadableStream({
      start(c) {
        c.enqueue(new TextEncoder().encode(text.slice(0, 50)));
        c.enqueue(new TextEncoder().encode(text.slice(50)));
        c.close();
      },
    });
    const seen: string[] = [];
    const result = await explainFlag(ID, false, (e) => seen.push(e.type), async () => new Response(body));
    expect(seen).toEqual(["sections", "writing", "failed", "writing", "done"]);
    expect(result).toEqual({ ok: true, explanation: EXPLANATION });
  });

  it("passes on the server's message, or says what failed", async () => {
    const failed = vi.fn<typeof fetch>(async () => stream({ type: "error", message: "Gemini's free tier is busy." }));
    expect(await explainFlag(ID, false, undefined, failed)).toEqual({ ok: false, error: "Gemini's free tier is busy." });
    const conflict = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "The SOPs haven't been indexed yet." }, { status: 409 }),
    );
    expect(await explainFlag(ID, false, undefined, conflict)).toEqual({
      ok: false,
      error: "The SOPs haven't been indexed yet.",
    });
    const gone = vi.fn<typeof fetch>(async () => new Response("", { status: 404 }));
    expect(await explainFlag(ID, false, undefined, gone)).toEqual({
      ok: false,
      error: "This flag no longer exists. Reload the page.",
    });
    const cut = vi.fn<typeof fetch>(async () => stream({ type: "sections", sources: [] }));
    expect(await explainFlag(ID, false, undefined, cut)).toEqual({
      ok: false,
      error: "The reply was cut off. Try again.",
    });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("network");
    });
    expect((await explainFlag(ID, false, undefined, offline)).ok).toBe(false);
  });

  it("names the model that wrote it", () => {
    expect(writerName("claude-haiku-5-5")).toBe("Claude Haiku");
    expect(writerName("gemini-3.5-flash")).toBe("Gemini Flash");
    expect(writerName("something-else")).toBe("something-else");
    expect(writerName(null)).toBe("the assistant");
  });
});

describe("the follow-up email (docs/sop-links.md, 5b)", () => {
  const EMAIL: FollowUp = {
    to: "Midwest Paper",
    to_kind: "vendor",
    subject: "Bill MPP-88412-A & MPP-88412",
    body: "Hello,\n\nCould you confirm?\n\nThanks",
    sources: [],
    model: "claude-haiku-5-5",
    reviewer: "Adaeze Okafor",
    written_at: null,
    current: true,
  };

  it("streams the draft from the flag's follow-up endpoint", async () => {
    const events = [
      { type: "sections", sources: [] },
      { type: "writing", model: "claude-haiku-5-5" },
      { type: "done", follow_up: EMAIL },
    ];
    const fetchFn = vi.fn<typeof fetch>(
      async () => new Response(events.map((e) => JSON.stringify(e) + "\n").join("")),
    );
    const seen: string[] = [];
    expect(await draftFollowUp(ID, true, (e) => seen.push(e.type), fetchFn)).toEqual({ ok: true, followUp: EMAIL });
    expect(seen).toEqual(["sections", "writing", "done"]);
    expect(fetchFn.mock.calls[0][0]).toBe(`/api/backend/flags/${ID}/follow-up?again=true`);
  });

  it("passes on an error event", async () => {
    const fetchFn = vi.fn<typeof fetch>(
      async () => new Response(JSON.stringify({ type: "error", message: "Couldn't draft it." }) + "\n"),
    );
    expect(await draftFollowUp(ID, false, undefined, fetchFn)).toEqual({ ok: false, error: "Couldn't draft it." });
  });

  it("opens the email app with the subject and body, and copies it whole", () => {
    expect(mailtoHref(EMAIL)).toBe(
      "mailto:?subject=Bill%20MPP-88412-A%20%26%20MPP-88412&body=Hello%2C%0A%0ACould%20you%20confirm%3F%0A%0AThanks",
    );
    expect(emailText(EMAIL)).toBe(
      "To: Midwest Paper\nSubject: Bill MPP-88412-A & MPP-88412\n\nHello,\n\nCould you confirm?\n\nThanks",
    );
  });
});
