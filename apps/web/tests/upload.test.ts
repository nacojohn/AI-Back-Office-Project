/** Upload page helpers and the template download (docs/upload.md, batch 2a). */
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { User } from "@/lib/auth/core";
import {
  MAX_UPLOAD_BYTES,
  checkUpload,
  describeRepeat,
  formatBytes,
  getUploadJob,
  percentDone,
  precheck,
  rowList,
  writeUpload,
  type UploadJob,
  type UploadPreview,
} from "@/lib/upload";

const state = vi.hoisted(() => ({ user: null as User | null }));
vi.mock("@/lib/auth/session", () => ({ getCurrentUser: async () => state.user }));

const STAFF: User = { id: "s0000000-0000-4000-8000-000000000002", email: "staff@test.invalid", fullName: "Test Staff", access: "staff" };

const PREVIEW: UploadPreview = {
  file: { name: "upload.csv", size: 12, sha256: "a".repeat(64) },
  rows: 3,
  ready: 3,
  ready_keep_repeats: 3,
  error_rows: 0,
  repeat_rows: 0,
  by_type: { Bill: 3 },
  first_date: "2026-11-03",
  last_date: "2026-11-05",
  errors: [],
  errors_total: 0,
  warnings: [],
  warnings_total: 0,
  repeats: [],
};

function file(name: string, size = 12) {
  return new File([new Uint8Array(size)], name);
}

describe("formatting", () => {
  it("lists rows and sizes the way the design does", () => {
    expect(rowList([1402])).toBe("Row 1,402");
    expect(rowList([1402, 1403])).toBe("Rows 1,402 and 1,403");
    expect(rowList([4, 9, 12])).toBe("Rows 4, 9 and 12");
    expect(formatBytes(320_000)).toBe("313 KB");
    expect(formatBytes(MAX_UPLOAD_BYTES)).toBe("4.0 MB");
  });

  it("describes a repeated group", () => {
    const text = describeRepeat({
      rows: [1402, 1403],
      txn_ids: ["KL-001401", "KL-001402"],
      vendor_or_customer: "Midwest Paper Products",
      amount: "4250.00",
      ref_no: "MPP-88412",
      date: "2026-11-03",
    });
    expect(text).toBe(
      "Rows 1,402 and 1,403 have the same vendor, amount, reference and date: Midwest Paper Products, $4,250.00, MPP-88412, 2026-11-03.",
    );
  });
});

describe("precheck", () => {
  it("accepts .xlsx and .csv up to 4 MB", () => {
    expect(precheck(file("Upload.XLSX"))).toBeNull();
    expect(precheck({ name: "upload.csv", size: MAX_UPLOAD_BYTES })).toBeNull();
  });

  it("refuses other types, empty files and files over 4 MB", () => {
    expect(precheck(file("upload.pdf"))).toMatch(".xlsx or .csv");
    expect(precheck(file("upload.csv", 0))).toMatch("empty");
    expect(precheck({ name: "upload.csv", size: MAX_UPLOAD_BYTES + 1 })).toMatch("limit is 4.0 MB");
  });
});

describe("checkUpload", () => {
  it("sends the file as the body, with its name in the query", async () => {
    const fetchFn = vi.fn<typeof fetch>().mockResolvedValue(Response.json(PREVIEW));
    const result = await checkUpload(file("Kestrel Nov.csv"), fetchFn);
    expect(result).toEqual({ ok: true, preview: PREVIEW });
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("/api/backend/uploads/check?name=Kestrel%20Nov.csv");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeInstanceOf(File);
  });

  it("does not send a file the precheck refuses", async () => {
    const fetchFn = vi.fn<typeof fetch>();
    const result = await checkUpload(file("upload.pdf"), fetchFn);
    expect(result.ok).toBe(false);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("shows the backend's message, or a plain one when there is none", async () => {
    const detail = "The header row must match the template exactly (missing approved_by).";
    const withDetail = vi.fn<typeof fetch>().mockResolvedValue(Response.json({ detail }, { status: 422 }));
    expect(await checkUpload(file("a.csv"), withDetail)).toEqual({ ok: false, error: detail });

    const tooLarge = vi.fn<typeof fetch>().mockResolvedValue(new Response("Request Entity Too Large", { status: 413 }));
    expect(await checkUpload(file("a.csv"), tooLarge)).toEqual({ ok: false, error: "The file is over 4.0 MB." });

    const offline = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("fetch failed"));
    const result = await checkUpload(file("a.csv"), offline);
    expect(result.ok === false && result.error).toMatch("Could not reach the server");
  });
});

describe("template download", () => {
  beforeEach(() => {
    state.user = null;
  });

  it("needs a signed-in user", async () => {
    const { GET } = await import("@/app/api/template/route");
    expect((await GET()).status).toBe(401);
  });

  it("serves the template from templates/", async () => {
    state.user = STAFF;
    const { GET } = await import("@/app/api/template/route");
    const res = await GET();
    expect(res.status).toBe(200);
    expect(res.headers.get("content-disposition")).toContain("Transaction Upload Template.xlsx");
    const bytes = new Uint8Array(await res.arrayBuffer());
    expect([bytes[0], bytes[1]]).toEqual([0x50, 0x4b]); // an .xlsx is a zip file
  });
});

describe("writing (batch 2c)", () => {
  const JOB: UploadJob = {
    id: "0b8f6a52-1a1e-4f0e-9a51-1c1d2e3f4a5b",
    status: "running",
    progress_done: 60,
    progress_total: 240,
    message: "Writing rows",
    result: {},
    created_at: "2026-12-10T22:00:00+00:00",
    updated_at: "2026-12-10T22:00:05+00:00",
  };

  it("sends the same file with the preview's fingerprint and the repeats choice", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB, { status: 202 }));
    const f = file("upload.csv");
    const result = await writeUpload(f, PREVIEW, true, fetchFn);
    expect(result).toEqual({ ok: true, job: JOB });
    const [url, init] = fetchFn.mock.calls[0];
    const sent = new URL(String(url), "http://localhost");
    expect(sent.pathname).toBe("/api/backend/uploads/write");
    expect(sent.searchParams.get("sha256")).toBe(PREVIEW.file.sha256);
    expect(sent.searchParams.get("keep_repeats")).toBe("true");
    expect(sent.searchParams.get("name")).toBe("upload.csv");
    expect(init!.method).toBe("POST");
    expect(init!.body).toBe(f);
  });

  it("shows the backend's reason when it refuses to start", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "Another upload is still running. Wait for it to finish." }, { status: 409 }),
    );
    expect(await writeUpload(file("upload.csv"), PREVIEW, false, fetchFn)).toEqual({
      ok: false,
      error: "Another upload is still running. Wait for it to finish.",
    });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("offline");
    });
    expect((await writeUpload(file("upload.csv"), PREVIEW, false, offline)).ok).toBe(false);
  });

  it("reads one job or the latest", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(JOB));
    await getUploadJob(JOB.id, fetchFn);
    await getUploadJob(undefined, fetchFn);
    expect(fetchFn.mock.calls.map(([u]) => String(u))).toEqual([
      `/api/backend/uploads/jobs/${JOB.id}`,
      "/api/backend/uploads/jobs/latest",
    ]);
    const none = vi.fn<typeof fetch>(async () => Response.json(null));
    expect(await getUploadJob(undefined, none)).toBeNull();
  });

  it("reports progress as a whole percentage", () => {
    expect(percentDone(JOB)).toBe(25);
    expect(percentDone({ ...JOB, progress_done: 239 })).toBe(99);
    expect(percentDone({ ...JOB, status: "done", progress_done: 0 })).toBe(100);
    expect(percentDone({ ...JOB, progress_total: 0 })).toBe(0);
  });
});
