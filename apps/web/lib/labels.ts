/** The answer key upload (docs/upload.md, batch 2d). Shared by the upload page and tests. */
import { MAX_UPLOAD_BYTES, formatBytes, type Problem } from "@/lib/upload";

export type LabelSummary = {
  total: number;
  anomalies: number;
  decoys: number;
  by_type: Record<string, number>;
  saved_at: string | null;
};

export type LabelResult = {
  file: { name: string; size: number };
  rows: number;
  saved: number;
  anomalies: number;
  decoys: number;
  not_found: { row: number; txn_id: string }[];
  not_found_total: number;
  related_not_found_total: number;
  summary: LabelSummary;
};

export type LabelRefusal = { error: string; errors: Problem[]; errorsTotal: number };

export type LabelUpload = { ok: true; result: LabelResult } | ({ ok: false } & LabelRefusal);

const OFFLINE = "Could not reach the server. Check your connection and try again.";

/** Refuses files the backend would refuse anyway, without sending them. */
export function precheckKey(file: Pick<File, "name" | "size">): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith(".csv") && !name.endsWith(".xlsx")) return "Choose the answer key: a .csv or .xlsx file.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) return `The file is ${formatBytes(file.size)}. The limit is ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  return null;
}

function refusal(error: string, errors: Problem[] = [], errorsTotal = 0): { ok: false } & LabelRefusal {
  return { ok: false, error, errors, errorsTotal };
}

/** Sends the answer key. The backend checks every row, finds each one in QuickBooks and
 *  replaces the saved labels; a key with any error saves nothing. */
export async function uploadLabels(file: File, fetchFn: typeof fetch = fetch): Promise<LabelUpload> {
  const problem = precheckKey(file);
  if (problem) return refusal(problem);
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/labels?name=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream" },
      body: file,
    });
  } catch {
    return refusal(OFFLINE);
  }
  if (res.ok) return { ok: true, result: (await res.json()) as LabelResult };

  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return refusal(detail);
  if (detail && typeof detail === "object" && "message" in detail) {
    const d = detail as { message: string; errors?: Problem[]; errors_total?: number };
    return refusal(d.message, d.errors ?? [], d.errors_total ?? d.errors?.length ?? 0);
  }
  if (res.status === 413) return refusal(`The file is over ${formatBytes(MAX_UPLOAD_BYTES)}.`);
  if (res.status === 401 || res.status === 403) return refusal("Only an Admin can upload. Sign in again and retry.");
  return refusal(`The answer key upload failed (error ${res.status}). Try again.`);
}

/** What the saved answer key holds. */
export async function getLabelSummary(fetchFn: typeof fetch = fetch): Promise<LabelSummary> {
  const res = await fetchFn("/api/backend/labels", { cache: "no-store" });
  if (!res.ok) throw new Error(`Reading the answer key failed (error ${res.status}).`);
  return (await res.json()) as LabelSummary;
}

/** "142 labels: 118 anomalies, 24 decoys". */
export function describeSummary(s: LabelSummary): string {
  if (s.total === 0) return "No answer key saved.";
  const n = (v: number, one: string, many: string) => `${v.toLocaleString("en-US")} ${v === 1 ? one : many}`;
  return `${n(s.total, "label", "labels")}: ${n(s.anomalies, "anomaly", "anomalies")}, ${n(s.decoys, "decoy", "decoys")}`;
}
