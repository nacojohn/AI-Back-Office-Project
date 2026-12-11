"use client";

import { useEffect, useRef, useState } from "react";

import { ProblemTable } from "@/components/upload-flow";
import {
  describeSummary,
  getLabelSummary,
  uploadLabels,
  type LabelRefusal,
  type LabelResult,
  type LabelSummary,
} from "@/lib/labels";
import { formatCount } from "@/lib/upload";

function savedAt(iso: string): string {
  return new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** The answer key upload (docs/upload.md, batch 2d): optional, test data only. */
export function LabelsUpload() {
  const input = useRef<HTMLInputElement>(null);
  const [summary, setSummary] = useState<LabelSummary | null>(null);
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState<LabelResult | null>(null);
  const [refused, setRefused] = useState<LabelRefusal | null>(null);

  useEffect(() => {
    let cancelled = false;
    getLabelSummary()
      .then((s) => !cancelled && setSummary(s))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  async function choose(file: File | undefined) {
    if (!file) return;
    setSending(true);
    setResult(null);
    setRefused(null);
    const outcome = await uploadLabels(file);
    setSending(false);
    if (outcome.ok) {
      setResult(outcome.result);
      setSummary(outcome.result.summary);
    } else setRefused(outcome);
    if (input.current) input.current.value = ""; // the same file can be chosen again
  }

  const missing = result?.not_found ?? [];
  return (
    <section className="card flex flex-col gap-3.5 p-[22px]" aria-labelledby="labels-title">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex flex-[1_1_420px] flex-col gap-1.5">
          <h2 id="labels-title" className="text-[17px] font-semibold">Answer key (test data, optional)</h2>
          <p className="text-sm leading-[21px] text-body">
            The generator&apos;s <code>answer_key.csv</code> marks planted anomalies and decoys, so the
            detector&apos;s accuracy can be measured. Upload it after the transactions are in QuickBooks.
            It is kept in the app only, never in QuickBooks, and replaces the key saved before.
          </p>
          <p className="text-[13px] text-muted">
            {summary ? describeSummary(summary) : "Reading the saved answer key..."}
            {summary?.saved_at ? ` · saved ${savedAt(summary.saved_at)}` : ""}
          </p>
        </div>
        <label
          htmlFor="labels-file"
          aria-disabled={sending}
          className={`btn-secondary ${sending ? "pointer-events-none opacity-60" : ""}`}
        >
          {sending ? "Finding rows in QuickBooks..." : "Upload answer key"}
        </label>
        <input
          ref={input}
          id="labels-file"
          type="file"
          accept=".csv,.xlsx"
          className="sr-only"
          onChange={(e) => choose(e.target.files?.[0])}
        />
      </div>

      {result && (
        <p role="status" className="text-sm">
          Saved {formatCount(result.saved)} of {formatCount(result.rows)} labels:{" "}
          {formatCount(result.anomalies)} anomalies, {formatCount(result.decoys)} decoys.
        </p>
      )}

      {result && result.not_found_total > 0 && (
        <div className="rounded-xl border border-warn-border bg-warn-bg px-5 py-4 text-sm leading-[21px] text-warn-dark">
          {formatCount(result.not_found_total)} {result.not_found_total === 1 ? "row was" : "rows were"} not found in
          QuickBooks and not saved: {missing.map((m) => m.txn_id).join(", ")}
          {result.not_found_total > missing.length ? ` and ${formatCount(result.not_found_total - missing.length)} more` : ""}.
          Upload those transactions, then the answer key again.
        </div>
      )}

      {result && result.related_not_found_total > 0 && (
        <p className="text-[13px] text-muted">
          {formatCount(result.related_not_found_total)} related{" "}
          {result.related_not_found_total === 1 ? "row was" : "rows were"} not found in QuickBooks; the labels
          were saved without {result.related_not_found_total === 1 ? "it" : "them"}.
        </p>
      )}

      {refused && (
        <>
          <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
            {refused.error}
          </p>
          {refused.errors.length > 0 && (
            <ProblemTable caption="Answer key errors" items={refused.errors} total={refused.errorsTotal} />
          )}
        </>
      )}
    </section>
  );
}
