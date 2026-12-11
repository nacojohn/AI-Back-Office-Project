"use client";

import { useEffect, useRef, useState } from "react";

import { FileIcon } from "@/components/icons";
import { ScanButton } from "@/components/scan-button";
import {
  UPLOAD_ACCEPT,
  checkUpload,
  describeRepeat,
  formatBytes,
  formatCount,
  getUploadJob,
  isFinished,
  percentDone,
  writeUpload,
  type Failure,
  type Problem,
  type UploadJob,
  type UploadPreview,
} from "@/lib/upload";

const POLL_MS = 2000;

const STEPS = ["Choose file", "Check rows", "Write to QuickBooks"];

function Steps({ current }: { current: number }) {
  return (
    <ol aria-label="Upload steps" className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
      {STEPS.map((s, i) => {
        const isCurrent = i === current;
        const done = i < current;
        return (
          <li
            key={s}
            aria-current={isCurrent ? "step" : undefined}
            className={`flex items-center gap-2.5 rounded-[10px] px-3.5 py-3 ${
              isCurrent ? "border-2 border-brand bg-brand-50 font-semibold text-brand" : "border border-line bg-white text-muted"
            }`}
          >
            <span
              className={`flex size-[26px] shrink-0 items-center justify-center rounded-full text-[13px] font-semibold ${
                isCurrent ? "bg-brand text-white" : done ? "bg-brand-100 text-brand" : "bg-[#f2f4f7] text-muted"
              }`}
            >
              {i + 1}
            </span>
            {s}
          </li>
        );
      })}
    </ol>
  );
}

export function ProblemTable({ caption, items, total }: { caption: string; items: Problem[]; total: number }) {
  return (
    <div className="card overflow-x-auto">
      <table className="data-table min-w-[760px]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" className="w-[10%]">ROW</th>
            <th scope="col" className="w-[14%]">TXN_ID</th>
            <th scope="col" className="w-[16%]">COLUMN</th>
            <th scope="col">PROBLEM</th>
          </tr>
        </thead>
        <tbody>
          {items.map((p, i) => (
            <tr key={`${p.row}-${p.column}-${i}`}>
              <th scope="row" className="font-medium">{formatCount(p.row)}</th>
              <td>{p.txn_id || "—"}</td>
              <td>{p.column}</td>
              <td>{p.problem}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {total > items.length && (
        <p className="border-t border-line px-4 py-3 text-[13px] text-muted">
          Showing the first {formatCount(items.length)} of {formatCount(total)}. Fix these and check the file again to see the rest.
        </p>
      )}
    </div>
  );
}

function FailureTable({ items, total }: { items: Failure[]; total: number }) {
  return (
    <div className="card overflow-x-auto">
      <table className="data-table min-w-[760px]">
        <caption className="sr-only">Rows QuickBooks refused</caption>
        <thead>
          <tr>
            <th scope="col" className="w-[10%]">ROW</th>
            <th scope="col" className="w-[14%]">TXN_ID</th>
            <th scope="col" className="w-[14%]">TYPE</th>
            <th scope="col">PROBLEM</th>
          </tr>
        </thead>
        <tbody>
          {items.map((f) => (
            <tr key={f.txn_id}>
              <th scope="row" className="font-medium">{formatCount(f.row)}</th>
              <td>{f.txn_id}</td>
              <td>{f.type}</td>
              <td>{f.problem}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {total > items.length && (
        <p className="border-t border-line px-4 py-3 text-[13px] text-muted">
          Showing the first {formatCount(items.length)} of {formatCount(total)}.
        </p>
      )}
    </div>
  );
}

function Tile({ value, label, tone }: { value: number; label: string; tone?: "danger" }) {
  const box = tone === "danger" ? "border-danger-border bg-danger-bg" : "border-line bg-white";
  return (
    <div className={`flex flex-col gap-1.5 rounded-xl border px-5 py-[18px] ${box}`}>
      <span className={`font-display text-[30px] font-semibold ${tone === "danger" ? "text-danger" : ""}`}>
        {formatCount(value)}
      </span>
      <span className={`text-sm ${tone === "danger" ? "text-danger-dark" : "text-muted"}`}>{label}</span>
    </div>
  );
}

/** Step 3: the upload's progress, then what happened. The job runs on the server, so
 *  the tab can be closed and the page picks it up again. */
function JobView({ job, onDone }: { job: UploadJob; onDone: () => void }) {
  const r = job.result;
  const finished = isFinished(job);
  const percent = percentDone(job);
  return (
    <>
      <Steps current={2} />

      <div className="card flex flex-col gap-3 px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="flex items-center gap-3">
            <FileIcon className="size-7 text-brand" />
            <span className="text-[15px] font-semibold">{r.file?.name ?? "Upload"}</span>
          </span>
          <span className="text-sm text-muted" aria-live="polite">
            {formatCount(job.progress_done)} of {formatCount(job.progress_total)} rows · {percent}%
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="Rows written"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
          className="h-2.5 overflow-hidden rounded-full bg-[#f2f4f7]"
        >
          <div
            className={`h-full rounded-full transition-[width] duration-500 ${job.status === "failed" ? "bg-danger" : "bg-brand"}`}
            style={{ width: `${percent}%` }}
          />
        </div>
        {!finished && (
          <p className="text-[13px] text-muted">
            {job.message ?? "Writing"}. You can close this tab; the upload keeps going.
          </p>
        )}
      </div>

      {job.status === "failed" && (
        <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
          {job.message}
        </p>
      )}

      {job.status === "done" && (
        <>
          <p role="status" className="text-[15px] font-semibold">Upload finished: {job.message}</p>
          <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-line px-5 py-4">
            <span className="text-sm text-body">
              Run a full scan to check the new transactions against the SOPs. It reads them back from QuickBooks first.
            </span>
            <ScanButton latest={null} />
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Tile value={r.written ?? 0} label="rows written to QuickBooks" />
            <Tile value={r.skipped ?? 0} label="rows already in QuickBooks, skipped" />
            <Tile value={r.failed ?? 0} label="rows QuickBooks refused" tone={r.failed ? "danger" : undefined} />
          </div>
          {(r.unlinked_as_purchase || r.unapplied_payments) ? (
            <ul className="flex flex-col gap-1 text-sm text-body">
              {r.unlinked_as_purchase ? (
                <li>
                  {formatCount(r.unlinked_as_purchase)} bill payments matched no bill and were written as
                  purchases with the memo &ldquo;Payment for&nbsp;&hellip;&rdquo;.
                </li>
              ) : null}
              {r.unapplied_payments ? (
                <li>{formatCount(r.unapplied_payments)} customer payments matched no invoice and were left unapplied.</li>
              ) : null}
            </ul>
          ) : null}
          {r.failures && r.failures.length > 0 && (
            <section className="flex flex-col gap-2.5">
              <h2 className="text-[17px] font-semibold">Rows QuickBooks refused</h2>
              <FailureTable items={r.failures} total={r.failed ?? r.failures.length} />
            </section>
          )}
        </>
      )}

      {finished && (
        <div>
          <button type="button" onClick={onDone} className="btn-secondary">
            Upload another file
          </button>
        </div>
      )}
    </>
  );
}

export function UploadFlow() {
  const input = useRef<HTMLInputElement>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<UploadPreview | null>(null);
  const [keepRepeats, setKeepRepeats] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [job, setJob] = useState<UploadJob | null>(null);
  const [starting, setStarting] = useState(false);

  // An upload still running from an earlier visit is shown instead of the file picker.
  useEffect(() => {
    let cancelled = false;
    getUploadJob()
      .then((latest) => {
        if (!cancelled && latest && !isFinished(latest)) setJob(latest);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const jobId = job?.id;
  const jobRunning = job !== null && !isFinished(job);
  useEffect(() => {
    if (!jobId || !jobRunning) return;
    const timer = setInterval(() => {
      getUploadJob(jobId)
        .then((next) => next && setJob(next))
        .catch(() => {}); // a missed poll is retried on the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, jobRunning]);

  async function choose(chosen: File | undefined) {
    if (!chosen) return;
    setChecking(true);
    setError(null);
    setPreview(null);
    setFile(null);
    setKeepRepeats(false);
    const result = await checkUpload(chosen);
    setChecking(false);
    if (result.ok) {
      setPreview(result.preview);
      setFile(chosen);
    } else setError(result.error);
    if (input.current) input.current.value = ""; // choosing the same file again re-checks it
  }

  async function startWrite() {
    if (!file || !preview) return;
    setStarting(true);
    setError(null);
    const result = await writeUpload(file, preview, keepRepeats);
    setStarting(false);
    if (result.ok) setJob(result.job);
    else setError(result.error);
  }

  function reset() {
    setPreview(null);
    setFile(null);
    setError(null);
    input.current?.click();
  }

  function startOver() {
    setJob(null);
    setPreview(null);
    setFile(null);
    setError(null);
  }

  if (job) return <JobView job={job} onDone={startOver} />;

  const fileInput = (
    <input
      ref={input}
      id="upload-file"
      type="file"
      accept={UPLOAD_ACCEPT}
      className="sr-only"
      onChange={(e) => choose(e.target.files?.[0])}
    />
  );

  if (!preview) {
    return (
      <>
        <Steps current={0} />
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            choose(e.dataTransfer.files[0]);
          }}
          className={`flex flex-col items-center gap-3 rounded-xl border-2 border-dashed px-6 py-12 text-center ${
            dragging ? "border-brand bg-brand-50" : "border-field bg-white"
          }`}
        >
          <FileIcon className="size-9 text-brand" />
          <p className="text-[15px] font-semibold">
            {checking ? "Checking every row..." : "Choose the transactions file, or drop it here"}
          </p>
          <p className="text-[13px] text-muted">
            Excel (.xlsx) or CSV made from the template, up to 4 MB. The file is checked, not stored.
          </p>
          <label htmlFor="upload-file" aria-disabled={checking} className={`btn-primary mt-1 ${checking ? "pointer-events-none opacity-60" : ""}`}>
            {checking ? "Checking..." : "Choose file"}
          </label>
          {fileInput}
        </div>
        {error && (
          <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
            {error}
          </p>
        )}
      </>
    );
  }

  const p = preview;
  const ready = keepRepeats ? p.ready_keep_repeats : p.ready;
  const range = p.first_date && p.last_date ? ` · ${p.first_date} to ${p.last_date}` : "";

  return (
    <>
      <Steps current={1} />

      <div className="card flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
        <div className="flex items-center gap-3">
          <FileIcon className="size-7 text-brand" />
          <span className="flex flex-col gap-0.5">
            <span className="text-[15px] font-semibold">{p.file.name}</span>
            <span className="text-[13px] text-muted">
              {formatCount(p.rows)} rows · {formatBytes(p.file.size)}
              {range}
            </span>
          </span>
        </div>
        <button type="button" onClick={reset} className="cursor-pointer text-sm font-medium text-brand hover:text-brand-dark">
          Choose a different file
        </button>
        {fileInput}
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="card flex flex-col gap-1.5 px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold">{formatCount(ready)}</span>
          <span className="text-sm text-muted">rows ready to write</span>
        </div>
        <div className="flex flex-col gap-1.5 rounded-xl border border-danger-border bg-danger-bg px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold text-danger">{formatCount(p.error_rows)}</span>
          <span className="text-sm text-danger-dark">rows with errors, will be skipped</span>
        </div>
        <div className="flex flex-col gap-1.5 rounded-xl border border-warn-border bg-warn-bg px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold text-warn">{formatCount(p.repeat_rows)}</span>
          <span className="text-sm text-warn-dark">rows repeated in this file</span>
        </div>
      </div>

      {p.errors_total > 0 && (
        <section className="flex flex-col gap-2.5">
          <h2 className="text-[17px] font-semibold">Errors</h2>
          <ProblemTable caption="Errors" items={p.errors} total={p.errors_total} />
        </section>
      )}

      {p.repeat_rows > 0 && (
        <section className="flex flex-col gap-2.5">
          <h2 className="text-[17px] font-semibold">Repeated in this file</h2>
          <div className="card flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
            <ul className="flex flex-[1_1_360px] flex-col gap-1.5 text-sm leading-[21px]">
              {p.repeats.slice(0, 5).map((g) => (
                <li key={g.rows.join("-")}>{describeRepeat(g)}</li>
              ))}
              {p.repeats.length > 5 && <li className="text-muted">And {formatCount(p.repeats.length - 5)} more groups.</li>}
            </ul>
            <fieldset className="flex gap-4 text-sm">
              <legend className="sr-only">Repeated rows</legend>
              <label className="flex min-h-11 items-center gap-2">
                <input type="radio" name="repeats" checked={!keepRepeats} onChange={() => setKeepRepeats(false)} className="size-[18px] accent-brand" />
                Keep first only
              </label>
              <label className="flex min-h-11 items-center gap-2">
                <input type="radio" name="repeats" checked={keepRepeats} onChange={() => setKeepRepeats(true)} className="size-[18px] accent-brand" />
                Keep both
              </label>
            </fieldset>
          </div>
        </section>
      )}

      {p.warnings_total > 0 && (
        <section className="flex flex-col gap-2.5">
          <details>
            <summary className="cursor-pointer text-[17px] font-semibold">
              Warnings ({formatCount(p.warnings_total)}): these rows are still written
            </summary>
            <div className="mt-2.5">
              <ProblemTable caption="Warnings" items={p.warnings} total={p.warnings_total} />
            </div>
          </details>
        </section>
      )}

      {error && (
        <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
        <p className="flex-[1_1_360px] text-[13px] leading-5 text-muted">
          Nothing has been written yet. Rows already in QuickBooks (matched by txn_id) are skipped, so
          an interrupted upload can be run again.
        </p>
        <div className="flex flex-wrap gap-2.5">
          <button type="button" onClick={reset} className="btn-secondary">
            Fix and re-upload
          </button>
          <button
            type="button"
            onClick={startWrite}
            disabled={starting || ready === 0}
            className={`btn-primary ${starting || ready === 0 ? "cursor-not-allowed opacity-60" : ""}`}
          >
            {starting
              ? "Starting..."
              : p.error_rows > 0
                ? `Skip ${formatCount(p.error_rows)} errors and write ${formatCount(ready)} rows`
                : `Write ${formatCount(ready)} rows`}
          </button>
        </div>
      </div>
    </>
  );
}
