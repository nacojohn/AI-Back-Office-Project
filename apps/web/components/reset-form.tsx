"use client";

import { useEffect, useState } from "react";

import { CONFIRM_WORD, getResetJob, startReset, type ResetJob } from "@/lib/reset";
import { formatCount, isFinished, percentDone } from "@/lib/upload";

const POLL_MS = 2000;

/** Reset confirmation and progress. The reset runs on the server, so the tab can be
 *  closed and the page picks it up again. */
export function ResetForm() {
  const [value, setValue] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<ResetJob | null>(null);

  // A reset still running from an earlier visit is shown again.
  useEffect(() => {
    let cancelled = false;
    getResetJob()
      .then((latest) => {
        if (!cancelled && latest && !isFinished(latest)) setJob(latest);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const jobId = job?.id;
  const running = job !== null && !isFinished(job);
  useEffect(() => {
    if (!jobId || !running) return;
    const timer = setInterval(() => {
      getResetJob(jobId)
        .then((next) => next && setJob(next))
        .catch(() => {}); // a missed poll is retried on the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, running]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setStarting(true);
    setError(null);
    const result = await startReset(value);
    setStarting(false);
    if (result.ok) {
      setJob(result.job);
      setValue("");
    } else setError(result.error);
  }

  const armed = value === CONFIRM_WORD && !starting && !running;
  return (
    <>
      <form className="flex flex-[1_1_360px] flex-wrap items-end gap-2.5" onSubmit={submit}>
        <div className="flex flex-[1_1_180px] flex-col gap-1.5">
          <label htmlFor="confirm" className="text-sm font-medium">
            Type {CONFIRM_WORD} to confirm
          </label>
          <input
            id="confirm"
            type="text"
            autoComplete="off"
            value={value}
            disabled={running}
            onChange={(e) => setValue(e.target.value)}
            className="field text-sm"
          />
        </div>
        <button
          type="submit"
          disabled={!armed}
          className={`h-11 rounded-lg px-4 text-sm font-semibold ${
            armed ? "cursor-pointer bg-danger text-white" : "cursor-not-allowed bg-[#fee4e2] text-danger-dark"
          }`}
        >
          {starting ? "Starting..." : running ? "Resetting..." : "Reset QuickBooks data"}
        </button>
      </form>

      {error && (
        <p role="alert" className="basis-full rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
          {error}
        </p>
      )}

      {job && <ResetProgress job={job} />}
    </>
  );
}

function ResetProgress({ job }: { job: ResetJob }) {
  const r = job.result;
  const finished = isFinished(job);
  const percent = percentDone(job);
  return (
    <div className="flex basis-full flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
        <span className="font-semibold">{finished ? "Reset finished" : (job.message ?? "Resetting")}</span>
        <span className="text-muted" aria-live="polite">
          {formatCount(job.progress_done)} of {formatCount(job.progress_total)} transactions deleted · {percent}%
        </span>
      </div>
      <div
        role="progressbar"
        aria-label="Transactions deleted"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        className="h-2.5 overflow-hidden rounded-full bg-[#f2f4f7]"
      >
        <div
          className={`h-full rounded-full bg-danger transition-[width] duration-500 ${job.status === "failed" ? "opacity-50" : ""}`}
          style={{ width: `${percent}%` }}
        />
      </div>
      {!finished && <p className="text-[13px] text-muted">You can close this tab; the reset keeps going.</p>}

      {job.status === "failed" && (
        <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
          {job.message}
        </p>
      )}

      {job.status === "done" && (
        <div role="status" className="flex flex-col gap-1.5 text-sm">
          <p>{job.message}</p>
          <p className="text-muted">
            Also cleared in the app: {formatCount(r.flags_deleted ?? 0)} flags, {formatCount(r.labels_deleted ?? 0)}{" "}
            answer-key labels and {formatCount(r.cached_deleted ?? 0)} cached transactions.
          </p>
          {r.failures && r.failures.length > 0 && (
            <div className="card mt-1 overflow-x-auto">
              <table className="data-table min-w-[640px]">
                <caption className="sr-only">Transactions QuickBooks would not delete</caption>
                <thead>
                  <tr>
                    <th scope="col" className="w-[18%]">TYPE</th>
                    <th scope="col" className="w-[12%]">ID</th>
                    <th scope="col" className="w-[16%]">DATE</th>
                    <th scope="col">PROBLEM</th>
                  </tr>
                </thead>
                <tbody>
                  {r.failures.map((f) => (
                    <tr key={`${f.type}-${f.id}`}>
                      <th scope="row" className="font-medium">{f.type}</th>
                      <td>{f.id}</td>
                      <td>{f.date ?? "—"}</td>
                      <td>{f.problem}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="border-t border-line px-4 py-3 text-[13px] text-muted">
                {(r.failed ?? 0) > r.failures.length
                  ? `Showing the first ${formatCount(r.failures.length)} of ${formatCount(r.failed ?? 0)}. `
                  : ""}
                Run the reset again to retry them, or delete them in QuickBooks.
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
