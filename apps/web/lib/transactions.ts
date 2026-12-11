/** The Transactions page and the QuickBooks sync (docs/upload.md, batch 2f). Shared
 *  by the page, the sync button and tests. */

import type { Severity } from "@/lib/mock-data";
import type { UploadJob } from "@/lib/upload";

export const TXN_TYPES = ["Bill", "BillPayment", "Expense", "Invoice", "Payment", "Deposit"] as const;
export type TxnType = (typeof TXN_TYPES)[number];

export const RANGES = {
  all: "All dates",
  "30d": "Last 30 days",
  month: "This month",
  "12m": "Last 12 months",
} as const;
export type RangeKey = keyof typeof RANGES;

export const PAGE_SIZE = 50;

export type Filters = { q: string; type: TxnType | ""; range: RangeKey; flagged: boolean; page: number };

export type TxnItem = {
  qbo_type: string;
  qbo_id: string;
  type: string;
  txn_id: string | null;
  date: string | null;
  party: string | null;
  category: string | null;
  amount: string | null;
  ref_no: string | null;
  linked_refs: string[];
  payment_method: string | null;
  entered_by: string | null;
  approved_by: string[];
  flags: { id: string; rule_id: string; severity: Severity }[];
};

export type TxnPage = { items: TxnItem[]; total: number; page: number; page_size: number };

export type SyncJob = Omit<UploadJob, "result"> & {
  result: {
    mode?: "changes" | "full";
    reason?: string | null;
    added?: number;
    updated?: number;
    deleted?: number;
    cached?: number;
  };
};

export type SyncStatus = {
  connected: boolean;
  company_name: string | null;
  synced_through: string | null;
  cached: number;
  cached_by_type: Record<string, number>;
  latest: SyncJob | null;
};

type Params = Record<string, string | string[] | undefined>;

function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value)?.trim() ?? "";
}

/** The page's filters from its URL; anything unknown falls back to the default. */
export function parseFilters(params: Params): Filters {
  const type = one(params.type);
  const range = one(params.range);
  const page = Number.parseInt(one(params.page), 10);
  return {
    q: one(params.q).slice(0, 100),
    type: (TXN_TYPES as readonly string[]).includes(type) ? (type as TxnType) : "",
    range: Object.hasOwn(RANGES, range) ? (range as RangeKey) : "all",
    flagged: one(params.flagged) === "1",
    page: Number.isFinite(page) && page > 0 ? page : 1,
  };
}

function isoDay(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/** First and last day of a range, counted back from `today` (UTC). */
export function rangeDates(range: RangeKey, today: Date): { from?: string; to?: string } {
  const to = isoDay(today);
  const day = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  if (range === "30d") day.setUTCDate(day.getUTCDate() - 29);
  else if (range === "month") day.setUTCDate(1);
  else if (range === "12m") day.setUTCFullYear(day.getUTCFullYear() - 1);
  else return {};
  return { from: isoDay(day), to };
}

/** The FastAPI path for one page of the list. */
export function backendPath(f: Filters, today: Date, pageSize = PAGE_SIZE): string {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.type) p.set("type", f.type);
  const { from, to } = rangeDates(f.range, today);
  if (from) p.set("date_from", from);
  if (to) p.set("date_to", to);
  if (f.flagged) p.set("flagged", "true");
  p.set("page", String(f.page));
  p.set("page_size", String(pageSize));
  return `transactions?${p}`;
}

/** The page's own URL for these filters, on another page of results. */
export function pageHref(f: Filters, page: number): string {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  if (f.type) p.set("type", f.type);
  if (f.range !== "all") p.set("range", f.range);
  if (f.flagged) p.set("flagged", "1");
  if (page > 1) p.set("page", String(page));
  const query = p.toString();
  return query ? `/transactions?${query}` : "/transactions";
}

export function isFiltered(f: Filters): boolean {
  return Boolean(f.q || f.type || f.range !== "all" || f.flagged);
}

/** "weekend_payment" -> "Weekend payment". */
export function ruleLabel(ruleId: string): string {
  const text = ruleId.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** When the cache was last brought up to date, in words. */
export function syncedLabel(iso: string | null, now: Date): string {
  if (!iso) return "never synced";
  const then = new Date(iso);
  const minutes = Math.round((now.getTime() - then.getTime()) / 60000);
  if (minutes < 1) return "synced just now";
  if (minutes < 60) return `synced ${minutes} min ago`;
  if (minutes < 24 * 60) return `synced ${Math.round(minutes / 60)} h ago`;
  return `synced ${then.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "UTC" })} UTC`;
}

export type StartSyncResult = { ok: true; job: SyncJob } | { ok: false; error: string };

const OFFLINE = "Could not reach the server. Check your connection and try again.";

/** Starts a sync: changes only, or every transaction when `full`. */
export async function startSync(full = false, fetchFn: typeof fetch = fetch): Promise<StartSyncResult> {
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/sync${full ? "?full=true" : ""}`, { method: "POST" });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: (await res.json()) as SyncJob };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 401) return { ok: false, error: "Your session ended. Sign in again." };
  return { ok: false, error: `Starting the sync failed (error ${res.status}). Try again.` };
}

/** One sync's progress, or the latest sync's when id is omitted (null if none yet). */
export async function getSyncJob(id?: string, fetchFn: typeof fetch = fetch): Promise<SyncJob | null> {
  const res = await fetchFn(`/api/backend/sync/jobs/${id ? encodeURIComponent(id) : "latest"}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Reading the sync failed (error ${res.status}).`);
  return (await res.json()) as SyncJob | null;
}
