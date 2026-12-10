import Link from "next/link";

import { FileIcon } from "@/components/icons";
import { PageHeader } from "@/components/page-header";
import { requireAdmin } from "@/lib/auth/session";
import { uploadPreview as u } from "@/lib/mock-data";

const steps = ["Choose file", "Check rows", "Write to QuickBooks", "Run full scan"];
const currentStep = 1;

export default async function UploadPage() {
  await requireAdmin();
  return (
    <main className="flex min-w-0 max-w-[1120px] flex-1 flex-col gap-6 px-10 py-8">
      <PageHeader
        title="Upload transactions"
        subtitle="Rows are checked here first. Nothing is written to QuickBooks until you confirm."
        actions={
          <a href="#" className="text-sm font-semibold">
            Download template (.xlsx)
          </a>
        }
      />

      <ol aria-label="Upload steps" className="grid grid-cols-2 gap-3 text-sm lg:grid-cols-4">
        {steps.map((s, i) => {
          const current = i === currentStep;
          const done = i < currentStep;
          return (
            <li
              key={s}
              aria-current={current ? "step" : undefined}
              className={`flex items-center gap-2.5 rounded-[10px] px-3.5 py-3 ${
                current ? "border-2 border-brand bg-brand-50 font-semibold text-brand" : "border border-line bg-white text-muted"
              }`}
            >
              <span
                className={`flex size-[26px] shrink-0 items-center justify-center rounded-full text-[13px] font-semibold ${
                  current ? "bg-brand text-white" : done ? "bg-brand-100 text-brand" : "bg-[#f2f4f7] text-muted"
                }`}
              >
                {i + 1}
              </span>
              {s}
            </li>
          );
        })}
      </ol>

      <div className="card flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
        <div className="flex items-center gap-3">
          <FileIcon className="size-7 text-brand" />
          <span className="flex flex-col gap-0.5">
            <span className="text-[15px] font-semibold">{u.fileName}</span>
            <span className="text-[13px] text-muted">{u.fileMeta}</span>
          </span>
        </div>
        <a href="#" className="text-sm font-medium">
          Choose a different file
        </a>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="card flex flex-col gap-1.5 px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold">{u.ready}</span>
          <span className="text-sm text-muted">rows ready to write</span>
        </div>
        <div className="flex flex-col gap-1.5 rounded-xl border border-danger-border bg-danger-bg px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold text-danger">{u.errorCount}</span>
          <span className="text-sm text-danger-dark">errors, will be skipped</span>
        </div>
        <div className="flex flex-col gap-1.5 rounded-xl border border-warn-border bg-warn-bg px-5 py-[18px]">
          <span className="font-display text-[30px] font-semibold text-warn">{u.repeatCount}</span>
          <span className="text-sm text-warn-dark">rows repeated in this file</span>
        </div>
      </div>

      <section className="flex flex-col gap-2.5">
        <h2 className="text-[17px] font-semibold">Errors</h2>
        <div className="card overflow-x-auto">
          <table className="data-table min-w-[760px]">
            <thead>
              <tr>
                <th scope="col" className="w-[10%]">ROW</th>
                <th scope="col" className="w-[14%]">TXN_ID</th>
                <th scope="col" className="w-[16%]">COLUMN</th>
                <th scope="col">PROBLEM</th>
              </tr>
            </thead>
            <tbody>
              {u.errors.map((e) => (
                <tr key={e.row}>
                  <th scope="row" className="font-medium">{e.row}</th>
                  <td>{e.txnId}</td>
                  <td>{e.column}</td>
                  <td>{e.problem}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flex flex-col gap-2.5">
        <h2 className="text-[17px] font-semibold">Repeated in this file</h2>
        <div className="card flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
          <span className="flex-[1_1_360px] text-sm leading-[21px]">{u.repeated}</span>
          <fieldset className="flex gap-4 text-sm">
            <legend className="sr-only">Repeated rows</legend>
            <label className="flex min-h-11 items-center gap-2">
              <input type="radio" name="dup" defaultChecked className="size-[18px] accent-brand" />
              Keep first only
            </label>
            <label className="flex min-h-11 items-center gap-2">
              <input type="radio" name="dup" className="size-[18px] accent-brand" />
              Keep both
            </label>
          </fieldset>
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-4 rounded-xl border border-dashed border-field bg-white px-5 py-4">
        <span className="flex flex-[1_1_320px] flex-col gap-0.5">
          <span className="text-[15px] font-semibold">Answer key (optional)</span>
          <span className="text-[13px] text-muted">
            A labels file for planted test anomalies. Stored in the app only, never in QuickBooks.
          </span>
        </span>
        <label htmlFor="key" className="btn-secondary">
          Add labels file
        </label>
        <input id="key" type="file" className="sr-only" />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
        <p className="flex-[1_1_360px] text-[13px] leading-5 text-muted">
          Writing {u.ready} rows takes about 5 minutes because of QuickBooks rate limits. Event
          checks pause during the upload, then you will be asked to run a full scan.
        </p>
        <div className="flex flex-wrap gap-2.5">
          <a href="#" className="btn-secondary">
            Fix and re-upload
          </a>
          {/* UI flow only: nothing is written yet. */}
          <Link href="/transactions" className="btn-primary">
            Skip {u.errorCount} errors and write {u.ready} rows
          </Link>
        </div>
      </div>
    </main>
  );
}
