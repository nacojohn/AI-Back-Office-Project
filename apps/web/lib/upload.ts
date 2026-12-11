/** Upload checks and preview (docs/upload.md, batch 2a) and writing to QuickBooks (2c).
 *  Shared by the upload page and tests. */

export const MAX_UPLOAD_BYTES = 4 * 1024 * 1024; // matches services/api app/uploads/template.py
export const UPLOAD_ACCEPT = ".xlsx,.csv";

export type Problem = { row: number; txn_id: string; column: string; problem: string };

export type RepeatGroup = {
  rows: number[];
  txn_ids: string[];
  vendor_or_customer: string;
  amount: string;
  ref_no: string;
  date: string;
};

export type UploadPreview = {
  file: { name: string; size: number; sha256: string };
  rows: number;
  ready: number;
  ready_keep_repeats: number;
  error_rows: number;
  repeat_rows: number;
  by_type: Record<string, number>;
  first_date: string | null;
  last_date: string | null;
  errors: Problem[];
  errors_total: number;
  warnings: Problem[];
  warnings_total: number;
  repeats: RepeatGroup[];
};

export type CheckResult = { ok: true; preview: UploadPreview } | { ok: false; error: string };

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatMoney(amount: string): string {
  return Number(amount).toLocaleString("en-US", { style: "currency", currency: "USD" });
}

/** "Row 4", "Rows 4 and 9", "Rows 4, 9 and 12". */
export function rowList(rows: number[]): string {
  const n = rows.map(formatCount);
  if (n.length === 1) return `Row ${n[0]}`;
  return `Rows ${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
}

export function describeRepeat(g: RepeatGroup): string {
  const ref = g.ref_no ? `, ${g.ref_no}` : "";
  const verb = g.rows.length === 2 ? "have" : "all have";
  return `${rowList(g.rows)} ${verb} the same vendor, amount, reference and date: ${g.vendor_or_customer}, ${formatMoney(g.amount)}${ref}, ${g.date}.`;
}

/** Refuses files the backend would refuse anyway, without sending them. */
export function precheck(file: Pick<File, "name" | "size">): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".xlsx") && !name.endsWith(".csv")) return "Choose an .xlsx or .csv file made from the template.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return `The file is ${formatBytes(file.size)}. The limit is ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  return null;
}

const OFFLINE = "Could not reach the server. Check your connection and try again.";

/** Sends the file to the backend, which reads it in memory, checks every row and keeps nothing. */
export async function checkUpload(file: File, fetchFn: typeof fetch = fetch): Promise<CheckResult> {
  const problem = precheck(file);
  if (problem) return { ok: false, error: problem };
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/uploads/check?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream" },
      body: file,
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, preview: (await res.json()) as UploadPreview };
  return { ok: false, error: await failure(res, "The check") };
}

async function failure(res: Response, what: string): Promise<string> {
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return detail;
  if (res.status === 413) return `The file is over ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  if (res.status === 401 || res.status === 403) return "Only an Admin can upload. Sign in again and retry.";
  return `${what} failed (error ${res.status}). Try again.`;
}

export type Failure = { row: number; txn_id: string; type: string; problem: string };

export type UploadJob = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  progress_done: number;
  progress_total: number;
  message: string | null;
  result: {
    file?: { name: string; size: number; sha256: string };
    written?: number;
    written_by_type?: Record<string, number>;
    skipped?: number;
    failed?: number;
    failures?: Failure[];
    unlinked_as_purchase?: number;
    unapplied_payments?: number;
  };
  created_at: string;
  updated_at: string;
};

export type JobResult = { ok: true; job: UploadJob } | { ok: false; error: string };

export function isFinished(job: Pick<UploadJob, "status">): boolean {
  return job.status === "done" || job.status === "failed";
}

export function percentDone(job: Pick<UploadJob, "status" | "progress_done" | "progress_total">): number {
  if (job.status === "done") return 100;
  if (!job.progress_total) return 0;
  return Math.min(100, Math.floor((job.progress_done / job.progress_total) * 100));
}

/** Sends the checked file again to be written. The backend re-checks it and refuses
 *  it if its fingerprint differs from the preview's. */
export async function writeUpload(
  file: File,
  preview: UploadPreview,
  keepRepeats: boolean,
  fetchFn: typeof fetch = fetch,
): Promise<JobResult> {
  const query = new URLSearchParams({
    name: file.name,
    sha256: preview.file.sha256,
    keep_repeats: String(keepRepeats),
  });
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/uploads/write?${query}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream" },
      body: file,
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: (await res.json()) as UploadJob };
  return { ok: false, error: await failure(res, "Starting the upload") };
}

/** One upload's progress, or the latest upload's when id is omitted (null if none yet). */
export async function getUploadJob(id?: string, fetchFn: typeof fetch = fetch): Promise<UploadJob | null> {
  const res = await fetchFn(`/api/backend/uploads/jobs/${id ? encodeURIComponent(id) : "latest"}`, { cache: "no-store" });
  if (!res.ok) throw new Error(await failure(res, "Reading the upload"));
  return (await res.json()) as UploadJob | null;
}
