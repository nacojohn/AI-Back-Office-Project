/** Reset QuickBooks data (docs/upload.md, "Reset"). */
import { describe, expect, it, vi } from "vitest";

import { getResetJob, startReset, type ResetJob } from "@/lib/reset";
import { percentDone } from "@/lib/upload";

const JOB: ResetJob = {
  id: "00000000-0000-4000-8000-000000000001",
  status: "running",
  progress_done: 30,
  progress_total: 120,
  message: "Deleting transactions",
  result: { found: 120 },
  created_at: "2026-12-10T15:00:00+00:00",
  updated_at: "2026-12-10T15:00:04+00:00",
};

describe("startReset", () => {
  it("sends the confirmation word", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB, { status: 202 }));
    expect(await startReset("CLEAR", fetchFn)).toEqual({ ok: true, job: JOB });
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("/api/backend/reset");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ confirm: "CLEAR" });
  });

  it("sends nothing unless CLEAR is typed exactly", async () => {
    const fetchFn = vi.fn<typeof fetch>();
    for (const typed of ["clear", "CLEAR ", ""]) {
      expect(await startReset(typed, fetchFn)).toEqual({ ok: false, error: "Type CLEAR to confirm." });
    }
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("shows the backend's reason, or a plain one", async () => {
    const busy = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "An upload is still running. Wait for it to finish." }, { status: 409 }),
    );
    expect(await startReset("CLEAR", busy)).toEqual({ ok: false, error: "An upload is still running. Wait for it to finish." });
    const staff = vi.fn<typeof fetch>(async () => new Response("", { status: 403 }));
    expect(await startReset("CLEAR", staff)).toEqual({ ok: false, error: "Only an Admin can reset. Sign in again and retry." });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await startReset("CLEAR", offline)).toMatchObject({ ok: false, error: expect.stringMatching(/Could not reach/) });
  });
});

describe("reset progress", () => {
  it("reads one reset or the latest", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB));
    await getResetJob(JOB.id, fetchFn);
    await getResetJob(undefined, fetchFn);
    expect(fetchFn.mock.calls.map(([u]) => String(u))).toEqual([
      `/api/backend/reset/jobs/${JOB.id}`,
      "/api/backend/reset/jobs/latest",
    ]);
    const none = vi.fn<typeof fetch>(async () => Response.json(null));
    expect(await getResetJob(undefined, none)).toBeNull();
  });

  it("reports progress as a whole percentage", () => {
    expect(percentDone(JOB)).toBe(25);
    expect(percentDone({ ...JOB, status: "done" })).toBe(100);
    expect(percentDone({ ...JOB, progress_total: 0 })).toBe(0);
  });
});
