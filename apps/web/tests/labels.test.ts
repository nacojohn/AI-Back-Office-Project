/** The answer key upload (docs/upload.md, batch 2d). */
import { describe, expect, it, vi } from "vitest";

import { describeSummary, getLabelSummary, precheckKey, uploadLabels, type LabelResult } from "@/lib/labels";
import { MAX_UPLOAD_BYTES } from "@/lib/upload";

function file(name: string, size = 12) {
  return new File([new Uint8Array(size)], name);
}

const SUMMARY = { total: 3, anomalies: 2, decoys: 1, by_type: { duplicate_payment: 2 }, saved_at: "2026-12-10T15:00:00+00:00" };

const RESULT: LabelResult = {
  file: { name: "answer_key.csv", size: 12 },
  rows: 4,
  saved: 3,
  anomalies: 2,
  decoys: 1,
  not_found: [{ row: 5, txn_id: "KL-000999" }],
  not_found_total: 1,
  related_not_found_total: 0,
  summary: SUMMARY,
};

describe("precheckKey", () => {
  it("accepts .csv and .xlsx up to 4 MB", () => {
    expect(precheckKey(file("answer_key.csv"))).toBeNull();
    expect(precheckKey(file("Answer Key.XLSX"))).toBeNull();
  });

  it("refuses other types, empty files and files over 4 MB", () => {
    expect(precheckKey(file("key.pdf"))).toBe("Choose the answer key: a .csv or .xlsx file.");
    expect(precheckKey(file("key.csv", 0))).toBe("The file is empty.");
    expect(precheckKey({ name: "key.csv", size: MAX_UPLOAD_BYTES + 1 })).toMatch(/limit is 4\.0 MB/);
  });
});

describe("uploadLabels", () => {
  it("sends the file as the body, with its name in the query", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(RESULT));
    const f = file("answer key.csv");
    expect(await uploadLabels(f, fetchFn)).toEqual({ ok: true, result: RESULT });
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("/api/backend/labels?name=answer%20key.csv");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(f);
  });

  it("does not send a file the precheck refuses", async () => {
    const fetchFn = vi.fn<typeof fetch>();
    const result = await uploadLabels(file("key.pdf"), fetchFn);
    expect(result.ok).toBe(false);
    expect(fetchFn).not.toHaveBeenCalled();
  });

  it("lists the rows of a refused key", async () => {
    const errors = [{ row: 3, txn_id: "KL-000104", column: "label", problem: "Must be anomaly or decoy." }];
    const detail = { message: "The answer key has errors.", errors, errors_total: 7 };
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json({ detail }, { status: 422 }));
    expect(await uploadLabels(file("k.csv"), fetchFn)).toEqual({
      ok: false,
      error: "The answer key has errors.",
      errors,
      errorsTotal: 7,
    });
  });

  it("shows the backend's message, or a plain one when there is none", async () => {
    const busy = vi.fn<typeof fetch>(async () => Response.json({ detail: "An upload is still running." }, { status: 409 }));
    expect(await uploadLabels(file("k.csv"), busy)).toMatchObject({ ok: false, error: "An upload is still running.", errors: [] });
    const staff = vi.fn<typeof fetch>(async () => new Response("", { status: 403 }));
    expect(await uploadLabels(file("k.csv"), staff)).toMatchObject({ error: "Only an Admin can upload. Sign in again and retry." });
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    expect(await uploadLabels(file("k.csv"), offline)).toMatchObject({ error: expect.stringMatching(/Could not reach/) });
  });
});

describe("summary", () => {
  it("reads the saved key", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => Response.json(SUMMARY));
    expect(await getLabelSummary(fetchFn)).toEqual(SUMMARY);
    expect(String(fetchFn.mock.calls[0][0])).toBe("/api/backend/labels");
  });

  it("describes it in words", () => {
    expect(describeSummary(SUMMARY)).toBe("3 labels: 2 anomalies, 1 decoy");
    expect(describeSummary({ ...SUMMARY, total: 0, anomalies: 0, decoys: 0 })).toBe("No answer key saved.");
  });
});
