/** Upload checks and preview (docs/upload.md, batch 2a). Shared by the upload page and tests. */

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
    return { ok: false, error: "Could not reach the server. Check your connection and try again." };
  }
  if (res.ok) return { ok: true, preview: (await res.json()) as UploadPreview };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 413) return { ok: false, error: `The file is over ${formatBytes(MAX_UPLOAD_BYTES)}.` };
  if (res.status === 401 || res.status === 403) return { ok: false, error: "Only an Admin can upload. Sign in again and retry." };
  return { ok: false, error: `The check failed (error ${res.status}). Try again.` };
}
