"use client";

import { useRef, useState } from "react";

import { FileIcon } from "@/components/icons";
import {
  UPLOAD_ACCEPT,
  checkUpload,
  describeRepeat,
  formatBytes,
  formatCount,
  type Problem,
  type UploadPreview,
} from "@/lib/upload";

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

function ProblemTable({ caption, items, total }: { caption: string; items: Problem[]; total: number }) {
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

export function UploadFlow() {
  const input = useRef<HTMLInputElement>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<UploadPreview | null>(null);
  const [keepRepeats, setKeepRepeats] = useState(false);
  const [dragging, setDragging] = useState(false);

  async function choose(file: File | undefined) {
    if (!file) return;
    setChecking(true);
    setError(null);
    setPreview(null);
    setKeepRepeats(false);
    const result = await checkUpload(file);
    setChecking(false);
    if (result.ok) setPreview(result.preview);
    else setError(result.error);
    if (input.current) input.current.value = ""; // choosing the same file again re-checks it
  }

  function reset() {
    setPreview(null);
    setError(null);
    input.current?.click();
  }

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

      <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
        <p className="flex-[1_1_360px] text-[13px] leading-5 text-muted">
          Nothing has been written yet. Writing to QuickBooks becomes available once QuickBooks is connected.
        </p>
        <div className="flex flex-wrap gap-2.5">
          <button type="button" onClick={reset} className="btn-secondary">
            Fix and re-upload
          </button>
          <button type="button" disabled className="btn-primary cursor-not-allowed opacity-60" title="Available once QuickBooks is connected">
            {p.error_rows > 0 ? `Skip ${formatCount(p.error_rows)} errors and write ${formatCount(ready)} rows` : `Write ${formatCount(ready)} rows`}
          </button>
        </div>
      </div>
    </>
  );
}
