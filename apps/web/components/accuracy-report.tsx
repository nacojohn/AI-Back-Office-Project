"use client";

import { useCallback, useEffect, useState } from "react";

import {
  describeRange,
  describeWrong,
  getAccuracy,
  percent,
  shortType,
  type AccuracyReport as Report,
  type AccuracyWindow,
} from "@/lib/accuracy";

function when(iso: string): string {
  return new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function Tile({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="flex flex-[1_1_180px] flex-col gap-1 rounded-[10px] border border-line-soft px-4 py-3">
      <span className="text-[13px] text-muted">{label}</span>
      <span className="text-[24px] font-semibold leading-8">{value}</span>
      <span className="text-[13px] text-muted">{detail}</span>
    </div>
  );
}

function WindowView({ w }: { w: AccuracyWindow }) {
  const t = w.total;
  const missed = w.checks.flatMap((c) => c.missed.map((m) => ({ ...m, type: c.rule_id })));
  return (
    <>
      <div className="flex flex-wrap gap-3">
        <Tile label="Recall" value={percent(t.recall)} detail={`${t.found} of ${t.planted} planted anomalies found`} />
        <Tile label="Precision" value={percent(t.precision)} detail={`${t.right} of ${t.flags} flags of the right type`} />
        <Tile
          label="Decoys left alone"
          value={percent(w.decoys.share)}
          detail={`${w.decoys.left_alone} of ${w.decoys.total} decoys not flagged`}
        />
      </div>

      <div className="overflow-x-auto rounded-[10px] border border-line-soft">
        <table className="data-table min-w-[760px] [&_td]:py-2.5 [&_th]:py-2.5">
          <caption className="sr-only">Accuracy by anomaly type, months {w.months}</caption>
          <thead>
            <tr>
              <th scope="col">CHECK</th>
              <th scope="col" className="text-right">PLANTED</th>
              <th scope="col" className="text-right">FOUND</th>
              <th scope="col" className="text-right">RECALL</th>
              <th scope="col" className="text-right">FLAGS</th>
              <th scope="col" className="text-right">PRECISION</th>
              <th scope="col">OTHER FLAGS</th>
            </tr>
          </thead>
          <tbody>
            {w.checks.map((c) => (
              <tr key={c.rule_id}>
                <th scope="row" className="font-normal">
                  {c.title}
                  <span className="block text-[12px] text-muted">{c.method === "rule" ? "Rule" : "Statistics"}</span>
                </th>
                <td className="text-right tabular-nums">{c.planted}</td>
                <td className="text-right tabular-nums">{c.found}</td>
                <td className="text-right tabular-nums">{percent(c.recall)}</td>
                <td className="text-right tabular-nums">{c.flags}</td>
                <td className="text-right tabular-nums">{percent(c.precision)}</td>
                <td className="text-[13px] text-muted">{describeWrong(c) || "None"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {missed.length > 0 && (
        <p className="text-sm leading-[21px]">
          <span className="font-semibold">Missed:</span>{" "}
          {missed.map((m) => `${m.txn_id} (${shortType(m.type)})`).join(", ")}.
        </p>
      )}
      {w.decoys.flagged.length > 0 && (
        <p className="text-sm leading-[21px]">
          <span className="font-semibold">Decoys flagged:</span>{" "}
          {w.decoys.flagged.map((d) => `${d.txn_id} (${d.rules.map(shortType).join(", ")})`).join(", ")}.
        </p>
      )}
    </>
  );
}

/** The accuracy report (docs/detection.md, batch 3d): Admin only, beside the answer key. */
export function AccuracyReport() {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [shown, setShown] = useState<"test" | "tuning">("test");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setReport(await getAccuracy());
    } catch (e) {
      setError((e as Error).message);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    let cancelled = false;
    getAccuracy()
      .then((r) => !cancelled && setReport(r))
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  const windows = report?.ready ? report.windows : [];
  const current = windows.find((w) => w.name === shown) ?? windows[0];
  return (
    <section className="card flex flex-col gap-3.5 p-[22px]" aria-labelledby="accuracy-title">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex flex-[1_1_420px] flex-col gap-1.5">
          <h2 id="accuracy-title" className="text-[17px] font-semibold">Detector accuracy</h2>
          <p className="text-sm leading-[21px] text-body">
            The saved flags scored against the answer key. The limits were tuned on months 1 to 12, so months 13 on
            are the fair test. A flag counts whatever its review status; a flag on an anomaly of another type counts
            against precision.
          </p>
          {report && (
            <p className="text-[13px] text-muted">
              {report.flags.toLocaleString("en-US")} flags, {report.labels.toLocaleString("en-US")} labels
              {report.last_scan ? ` · last scan ${when(report.last_scan)}` : ""}
            </p>
          )}
        </div>
        <button type="button" onClick={load} disabled={loading} className="btn-secondary disabled:opacity-60">
          {loading ? "Scoring..." : "Refresh"}
        </button>
      </div>

      {error && (
        <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
          {error}
        </p>
      )}
      {report && !report.ready && <p className="text-sm text-muted">{report.reason}</p>}

      {current && (
        <>
          {windows.length > 1 && (
            <div className="flex gap-2" role="group" aria-label="Months scored">
              {windows.map((w) => (
                <button
                  key={w.name}
                  type="button"
                  aria-pressed={w.name === current.name}
                  onClick={() => setShown(w.name)}
                  className={`rounded-lg border px-3 py-1.5 text-sm ${
                    w.name === current.name ? "border-brand bg-brand-50 font-semibold text-brand" : "cursor-pointer border-line-soft text-muted"
                  }`}
                >
                  Months {w.months} ({w.name === "test" ? "test" : "tuning"}) · {describeRange(w.first, w.last)}
                </button>
              ))}
            </div>
          )}
          <WindowView w={current} />
          {report?.ready && report.labels_not_cached > 0 && (
            <p className="text-[13px] text-muted">
              {report.labels_not_cached} labelled {report.labels_not_cached === 1 ? "row is" : "rows are"} no longer in
              the cache and not scored.
            </p>
          )}
        </>
      )}
    </section>
  );
}
