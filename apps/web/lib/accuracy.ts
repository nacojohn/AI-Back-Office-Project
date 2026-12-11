/** The accuracy report (docs/detection.md, batch 3d): the saved flags scored against the
 *  answer key. Shared by the upload page and tests. */

export type WrongFlag =
  | { txn_id: string; on: "anomaly"; type: string | null }
  | { txn_id: string; on: "decoy"; note: string | null }
  | { txn_id: string; on: "normal" };

export type Score = {
  planted: number;
  found: number;
  recall: number | null;
  flags: number;
  right: number;
  on_other_anomaly: number;
  on_decoy: number;
  on_normal: number;
  precision: number | null;
};

export type CheckScore = Score & {
  rule_id: string;
  title: string;
  method: "rule" | "statistics";
  missed: { txn_id: string; note: string | null }[];
  wrong: WrongFlag[];
};

export type AccuracyWindow = {
  name: "tuning" | "test";
  first: string;
  last: string;
  months: string;
  checks: CheckScore[];
  total: Score;
  decoys: {
    total: number;
    left_alone: number;
    share: number | null;
    flagged: { txn_id: string; note: string | null; rules: string[] }[];
  };
};

type Base = { labels: number; flags: number; last_scan: string | null };

export type AccuracyReport =
  | (Base & { ready: false; reason: string })
  | (Base & {
      ready: true;
      start: string;
      end: string;
      labels_not_cached: number;
      flags_not_cached: number;
      windows: AccuracyWindow[];
    });

export async function getAccuracy(fetchFn: typeof fetch = fetch): Promise<AccuracyReport> {
  let res: Response;
  try {
    res = await fetchFn("/api/backend/accuracy", { cache: "no-store" });
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  if (res.status === 401 || res.status === 403) throw new Error("Only an Admin can see the accuracy report.");
  if (!res.ok) throw new Error(`Reading the accuracy report failed (error ${res.status}).`);
  return (await res.json()) as AccuracyReport;
}

/** 0.9778 -> "98%", 1 -> "100%", 0.995 -> "99.5%"; no value -> "–". */
export function percent(value: number | null): string {
  if (value === null) return "–";
  const p = value * 100;
  if (p === 100 || p === 0) return `${p}%`;
  const rounded = Math.round(p);
  // Never round a near miss up to 100% or down to 0%.
  if (rounded === 100 || rounded === 0) return `${p.toFixed(1)}%`;
  return `${rounded}%`;
}

const SHORT: Record<string, string> = {
  duplicate_payment: "duplicate",
  split_under_limit: "split",
  missing_approval: "missing approval",
  same_person: "same person",
  new_vendor_large: "new vendor",
  amount_spike: "spike",
  unusual_combination: "unusual combination",
  weekend_payment: "weekend",
  round_amount: "round amount",
  payment_no_bill: "payment with no bill",
  budget_overrun: "budget overrun",
};

/** A short name for an anomaly type: "split", "budget overrun". */
export function shortType(type: string | null): string {
  return type ? (SHORT[type] ?? type.replaceAll("_", " ")) : "another";
}

/** Where a check's wrong flags landed: "1 on a split, 1 on a normal row". */
export function describeWrong(check: Pick<CheckScore, "wrong" | "on_other_anomaly" | "on_decoy" | "on_normal">): string {
  const parts: string[] = [];
  const types = [...new Set(check.wrong.flatMap((w) => (w.on === "anomaly" ? [shortType(w.type)] : [])))];
  if (check.on_other_anomaly)
    parts.push(`${check.on_other_anomaly} on ${types.length === 1 ? `a ${types[0]}` : "other anomalies"}`);
  if (check.on_decoy) parts.push(`${check.on_decoy} on ${check.on_decoy === 1 ? "a decoy" : "decoys"}`);
  if (check.on_normal) parts.push(`${check.on_normal} on ${check.on_normal === 1 ? "a normal row" : "normal rows"}`);
  return parts.join(", ");
}

/** "Jul 2026 to Dec 2026". */
export function describeRange(first: string, last: string): string {
  const month = (iso: string) =>
    new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
  return `${month(first)} to ${month(last)}`;
}
