/** The flags inbox and the full scan (docs/detection.md, batches 3a and 3c). Shared by
 *  the Flags and Overview pages, the scan button, the review form and tests. */

import type { Source } from "@/lib/assistant";
import type { Severity } from "@/lib/mock-data";
import type { UploadJob } from "@/lib/upload";

export const FLAG_STATUSES = ["open", "confirmed", "dismissed"] as const;
export type FlagStatus = (typeof FLAG_STATUSES)[number];
export const STATUS_LABEL: Record<FlagStatus, string> = { open: "Open", confirmed: "Confirmed", dismissed: "Dismissed" };

export const FLAGS_PAGE_SIZE = 50;

export type FlagSummary = {
  id: string;
  rule_id: string;
  title: string;
  severity: Severity;
  status: FlagStatus;
  qbo_type: string;
  qbo_id: string;
  type: string;
  txn_id: string | null;
  date: string | null;
  party: string | null;
  amount: string | null;
  reason: string | null;
  sop: string | null;
  created_at: string | null;
  reviewed_at: string | null;
};

export type FlagCounts = Record<FlagStatus, number>;

export type FlagPage = { items: FlagSummary[]; total: number; page: number; page_size: number; counts: FlagCounts };

export type FlagRecord = {
  qbo_type: string;
  qbo_id: string;
  type: string;
  found: boolean;
  txn_id: string | null;
  ref_no?: string | null;
  date?: string | null;
  due_date?: string | null;
  party?: string | null;
  category?: string | null;
  amount?: string | null;
  payment_method?: string | null;
  entered_by?: string | null;
  approved_by?: string[];
  memo?: string | null;
  state?: string;
  deleted?: boolean;
};

export type Citation = { tag: string; title: string | null; section: string | null; text: string | null; link: string | null };

export type FlagDetail = FlagSummary & {
  method: "rule" | "statistics" | null;
  trigger: string;
  details: Record<string, unknown>;
  record: FlagRecord;
  related: FlagRecord[];
  citations: Citation[];
  explanation: Explanation | null;
  follow_up: FollowUp | null;
  other_flags: { id: string; title: string; severity: Severity; status: FlagStatus }[];
  review_note: string | null;
  reviewed_by: string | null;
};

/** Written by the answer model on first opening, then cached (docs/sop-links.md, 5a). */
export type Explanation = {
  text: string;
  steps: { text: string; cite: string }[];
  sources: Source[];
  model: string | null;
  written_at: string | null;
  current: boolean; // written from the active SOP index
};

export type ScanJob = Omit<UploadJob, "result"> & {
  result: {
    checked?: number;
    new?: number;
    new_by_severity?: Partial<Record<Severity, number>>;
    already_flagged?: number;
  };
};

export type FlagsSummary = {
  counts: FlagCounts;
  open_by_severity: Record<Severity, number>;
  held_bills: number;
  cached: number;
  latest_scan: ScanJob | null;
};

export type ReviewAction = "confirm" | "dismiss" | "reopen";

type Params = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value)?.trim() ?? "";
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type Inbox = { status: FlagStatus; id: string | null; page: number };

/** The inbox's state from its URL; anything unknown falls back to the default. */
export function parseInbox(params: Params): Inbox {
  const status = one(params.status);
  const id = one(params.id);
  const page = Number.parseInt(one(params.page), 10);
  return {
    status: (FLAG_STATUSES as readonly string[]).includes(status) ? (status as FlagStatus) : "open",
    id: UUID.test(id) ? id : null,
    page: Number.isFinite(page) && page > 0 ? page : 1,
  };
}

export function listPath(inbox: Inbox, pageSize = FLAGS_PAGE_SIZE): string {
  return `flags?${new URLSearchParams({ status: inbox.status, page: String(inbox.page), page_size: String(pageSize) })}`;
}

/** The Flags page's own URL. */
export function inboxHref(status: FlagStatus, id?: string | null, page = 1): string {
  const p = new URLSearchParams();
  if (status !== "open") p.set("status", status);
  if (page > 1) p.set("page", String(page));
  if (id) p.set("id", id);
  const query = p.toString();
  return query ? `/flags?${query}` : "/flags";
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-06" -> "Nov 6, 2026". */
export function formatDay(iso: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  if (!m) return "";
  return `${MONTHS[Number(m[2]) - 1]} ${Number(m[3])}, ${m[1]}`;
}

function money(amount: string | null | undefined): string {
  return amount ? Number(amount).toLocaleString("en-US", { style: "currency", currency: "USD" }) : "";
}

/** "Bill MPP-88412" or "Expense KL-000104". */
export function recordLabel(r: Pick<FlagRecord, "type" | "ref_no" | "txn_id" | "qbo_id">): string {
  return `${r.type} ${r.ref_no || r.txn_id || `#${r.qbo_id}`}`;
}

/** The lines of a record card: what, when, who. */
export function recordLines(r: FlagRecord): string[] {
  if (!r.found) return ["No longer in the cached copy of QuickBooks"];
  const lines = [[formatDay(r.date), money(r.amount)].filter(Boolean).join(" · ")];
  if (r.party) lines.push(r.category ? `${r.party} · ${r.category}` : r.party);
  if (r.memo) lines.push(r.memo);
  if (r.entered_by) lines.push(`Entered by ${r.entered_by}`);
  if (r.type === "Bill" || r.type === "BillPayment" || r.type === "Expense") {
    lines.push(r.approved_by?.length ? `Approved by ${r.approved_by.join(" and ")}` : "Approved by: none recorded");
  }
  if (r.txn_id && r.ref_no) lines.push(r.txn_id);
  return lines.filter(Boolean);
}

/** "2 High · 5 Medium · 9 Low", leaving out zeros. */
export function severityLine(by: Partial<Record<Severity, number>>): string {
  const parts = (["high", "medium", "low"] as const)
    .filter((s) => by[s])
    .map((s) => `${by[s]} ${s.charAt(0).toUpperCase()}${s.slice(1)}`);
  return parts.length ? parts.join(" · ") : "None open";
}

const OFFLINE = "Could not reach the server. Check your connection and try again.";

async function errorText(res: Response, what: string): Promise<string> {
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return detail;
  if (res.status === 401) return "Your session ended. Sign in again.";
  if (res.status === 404) return "This flag no longer exists. Reload the page.";
  return `${what} failed (error ${res.status}). Try again.`;
}

export type ReviewResult = { ok: true; flag: FlagDetail } | { ok: false; error: string };

/** Confirms, dismisses (a reason is required, FIN-10 Section 5) or reopens a flag. */
export async function reviewFlag(
  id: string,
  action: ReviewAction,
  note: string,
  fetchFn: typeof fetch = fetch,
): Promise<ReviewResult> {
  const text = note.trim();
  if (action === "dismiss" && !text) return { ok: false, error: "Give a reason for dismissing the flag." };
  if (text.length > 1000) return { ok: false, error: "Keep the note under 1,000 characters." };
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/flags/${encodeURIComponent(id)}/review`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ action, note: action === "reopen" ? "" : text }),
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, flag: (await res.json()) as FlagDetail };
  return { ok: false, error: await errorText(res, "Saving the review") };
}

export type ExplainResult = { ok: true; explanation: Explanation } | { ok: false; error: string };

/** What the server reports while a model writes for a flag (docs/sop-links.md, 5a and 5b). */
export type ProgressEvent =
  | { type: "sections"; sources: Source[] }
  | { type: "writing"; model: string | null }
  | { type: "failed"; model: string | null; message: string }
  | { type: "error"; message: string };

export type ExplainEvent = ProgressEvent | { type: "done"; explanation: Explanation };

/** A follow-up email draft (docs/sop-links.md, 5b). The app never sends it. */
export type FollowUp = {
  to: string;
  to_kind: "vendor" | "colleague";
  subject: string;
  body: string;
  sources: Source[];
  model: string | null;
  reviewer: string | null;
  written_at: string | null;
  current: boolean; // drafted from the active SOP index
};

export type FollowUpEvent = ProgressEvent | { type: "done"; follow_up: FollowUp };
export type FollowUpResult = { ok: true; followUp: FollowUp } | { ok: false; error: string };

/** Posts to one of a flag's writing endpoints and reads its stream of events to the
 *  end, passing each to `onProgress`; returns the "done" event or the error. */
async function writeForFlag<E extends { type: string }>(
  path: string,
  what: string,
  onProgress: (event: E) => void,
  fetchFn: typeof fetch,
): Promise<{ ok: true; done: E } | { ok: false; error: string }> {
  let res: Response;
  try {
    res = await fetchFn(path, { method: "POST" });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (!res.ok || !res.body) return { ok: false, error: await errorText(res, what) };

  let result: { ok: true; done: E } | { ok: false; error: string } | null = null;
  const take = (line: string) => {
    if (!line.trim()) return;
    const event = JSON.parse(line) as E;
    if (event.type === "done") result = { ok: true, done: event };
    else if (event.type === "error") result = { ok: false, error: (event as { message?: string }).message ?? "" };
    onProgress(event);
  };
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffered = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffered += value;
      const lines = buffered.split("\n");
      buffered = lines.pop() ?? "";
      lines.forEach(take);
    }
    take(buffered);
  } catch {
    return { ok: false, error: "The connection dropped while it was being written. Try again." };
  }
  return result ?? { ok: false, error: "The reply was cut off. Try again." };
}

function flagPath(id: string, action: string, again: boolean): string {
  return `/api/backend/flags/${encodeURIComponent(id)}/${action}${again ? "?again=true" : ""}`;
}

/** The flag's explanation and next steps: the cached ones, or written now, which can
 *  take from a few seconds to a minute. Each step of the writing is passed to
 *  `onProgress` as it happens. `again` writes them anew. */
export async function explainFlag(
  id: string,
  again = false,
  onProgress: (event: ExplainEvent) => void = () => {},
  fetchFn: typeof fetch = fetch,
): Promise<ExplainResult> {
  const r = await writeForFlag<ExplainEvent>(flagPath(id, "explanation", again), "Explaining the flag", onProgress, fetchFn);
  if (!r.ok) return r;
  return { ok: true, explanation: (r.done as Extract<ExplainEvent, { type: "done" }>).explanation };
}

/** A follow-up email for the flag: the latest draft, or a new one (`again`). */
export async function draftFollowUp(
  id: string,
  again = false,
  onProgress: (event: FollowUpEvent) => void = () => {},
  fetchFn: typeof fetch = fetch,
): Promise<FollowUpResult> {
  const r = await writeForFlag<FollowUpEvent>(flagPath(id, "follow-up", again), "Drafting the email", onProgress, fetchFn);
  if (!r.ok) return r;
  return { ok: true, followUp: (r.done as Extract<FollowUpEvent, { type: "done" }>).follow_up };
}

/** "mailto:" with the subject and body filled in, for the person's own email app. The
 *  vendor's address isn't in the app, so "to" is left for them to fill in. */
export function mailtoHref(email: Pick<FollowUp, "subject" | "body">): string {
  return `mailto:?subject=${encodeURIComponent(email.subject)}&body=${encodeURIComponent(email.body)}`;
}

/** What "Copy" puts on the clipboard. */
export function emailText(email: Pick<FollowUp, "to" | "subject" | "body">): string {
  return `To: ${email.to}\nSubject: ${email.subject}\n\n${email.body}`;
}

/** The writer's name for people: "Claude Haiku", "Gemini Flash", or the model id. */
export function writerName(model: string | null): string {
  if (!model) return "the assistant";
  if (model.startsWith("claude-haiku")) return "Claude Haiku";
  if (model.startsWith("claude")) return "Claude";
  if (/^gemini-[\d.]+-flash/.test(model)) return "Gemini Flash";
  return model;
}

export type StartScanResult = { ok: true; job: ScanJob } | { ok: false; error: string };

/** Starts a full scan: sync with QuickBooks, then every check. */
export async function startScan(fetchFn: typeof fetch = fetch): Promise<StartScanResult> {
  let res: Response;
  try {
    res = await fetchFn("/api/backend/scan", { method: "POST" });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: (await res.json()) as ScanJob };
  return { ok: false, error: await errorText(res, "Starting the scan") };
}

/** One scan's progress, or the latest scan's when id is omitted (null if none yet). */
export async function getScanJob(id?: string, fetchFn: typeof fetch = fetch): Promise<ScanJob | null> {
  const res = await fetchFn(`/api/backend/scan/jobs/${id ? encodeURIComponent(id) : "latest"}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Reading the scan failed (error ${res.status}).`);
  return (await res.json()) as ScanJob | null;
}

/** FIN-10, Section 5: only the Controller dismisses a High flag. The app has no
 *  Controller role, so an Admin stands in for it. The server checks this too. */
export function canDismiss(severity: Severity, access: "admin" | "staff"): boolean {
  return severity !== "high" || access === "admin";
}
