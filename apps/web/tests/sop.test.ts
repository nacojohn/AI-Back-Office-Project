/** The SOP index and its resync on the Admin page (docs/assistant.md, batch 4b). */
import { describe, expect, it, vi } from "vitest";

import { getResyncJob, indexLabel, resyncProgress, startResync, type ResyncJob, type SopIndex } from "@/lib/sop";

const JOB: ResyncJob = {
  id: "00000000-0000-4000-8000-000000000004",
  status: "running",
  progress_done: 2,
  progress_total: 3,
  message: "Reading 3 files from Drive",
  result: {},
  created_at: "2026-12-10T15:00:00Z",
  updated_at: "2026-12-10T15:00:05Z",
};

const INDEX: SopIndex = {
  id: "00000000-0000-4000-8000-000000000005",
  encoder: "gemini-embedding-001",
  documents: 19,
  sections: 1112,
  built_at: "2026-12-09T16:10:00Z",
  files: [],
};

describe("startResync", () => {
  it("starts a resync of changed files, or of every file", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB, { status: 202 }));
    expect(await startResync(false, fetchFn)).toEqual({ ok: true, job: JOB });
    await startResync(true, fetchFn);
    expect(fetchFn.mock.calls.map(([u, init]) => [String(u), init?.method])).toEqual([
      ["/api/backend/sop/resync", "POST"],
      ["/api/backend/sop/resync?full=true", "POST"],
    ]);
  });

  it("shows the backend's reason, or a plain one", async () => {
    const busy = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "An SOP resync is already running. Wait for it to finish." }, { status: 409 }),
    );
    expect(await startResync(false, busy)).toEqual({
      ok: false,
      error: "An SOP resync is already running. Wait for it to finish.",
    });
    const staff = vi.fn<typeof fetch>(async () => new Response("", { status: 403 }));
    expect(await startResync(false, staff)).toEqual({ ok: false, error: "Only an Admin can resync the SOPs." });
    const broken = vi.fn<typeof fetch>(async () => new Response("", { status: 500 }));
    expect(await startResync(false, broken)).toEqual({
      ok: false,
      error: "Starting the resync failed (error 500). Try again.",
    });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await startResync(false, offline)).toMatchObject({ ok: false, error: expect.stringMatching(/Could not reach/) });
  });
});

describe("resync progress", () => {
  it("reads one resync or the latest", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB));
    await getResyncJob(JOB.id, fetchFn);
    await getResyncJob(undefined, fetchFn);
    expect(fetchFn.mock.calls.map(([u]) => String(u))).toEqual([
      `/api/backend/sop/resync/jobs/${JOB.id}`,
      "/api/backend/sop/resync/jobs/latest",
    ]);
    const failing = vi.fn<typeof fetch>(async () => new Response("", { status: 502 }));
    await expect(getResyncJob(undefined, failing)).rejects.toThrow("error 502");
  });

  it("counts files while reading, then shows the step", () => {
    expect(resyncProgress(JOB)).toBe("Reading 3 files from Drive · 2 of 3");
    expect(resyncProgress({ ...JOB, progress_done: 3, message: "Embedding sections: 90 of 112" })).toBe(
      "Embedding sections: 90 of 112",
    );
  });
});

describe("indexLabel", () => {
  it("says when the index was built and how big it is", () => {
    expect(indexLabel(INDEX)).toBe("Last resync Dec 9, 4:10 PM UTC · 1,112 sections indexed");
    expect(indexLabel(null)).toBe("Not indexed yet. Resync to build the index.");
  });
});
