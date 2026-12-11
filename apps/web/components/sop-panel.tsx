"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { StatusPill } from "@/components/badges";
import { getResyncJob, indexLabel, resyncProgress, startResync, type ResyncJob, type SopStatus } from "@/lib/sop";
import { isFinished } from "@/lib/upload";

const POLL_MS = 2000;

/** The Admin page's "SOP source" panel: the active index and the resync. The resync runs
 *  on the server, so leaving the page doesn't stop it and a reopened page picks it up. */
export function SopPanel({ status }: { status: SopStatus | null }) {
  const router = useRouter();
  const latest = status?.latest ?? null;
  const [job, setJob] = useState<ResyncJob | null>(latest);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // A resync started elsewhere on the page (an encoder switch) arrives as a new latest job
  // after a refresh: follow it.
  const [seen, setSeen] = useState(latest?.id);
  if (latest && latest.id !== seen) {
    setSeen(latest.id);
    if (latest.id !== job?.id) setJob(latest);
  }

  const jobId = job?.id;
  const running = job !== null && !isFinished(job);
  useEffect(() => {
    if (!jobId || !running) return;
    const timer = setInterval(() => {
      getResyncJob(jobId)
        .then((next) => {
          if (!next) return;
          setJob(next);
          if (isFinished(next)) router.refresh();
        })
        .catch(() => {}); // a missed poll is retried on the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, running, router]);

  async function resync(full: boolean) {
    setStarting(true);
    setError(null);
    const result = await startResync(full);
    setStarting(false);
    if (result.ok) setJob(result.job);
    else setError(result.error);
  }

  const index = status?.active ?? null;
  const busy = starting || running;
  const skipped = job?.status === "done" ? (job.result.skipped ?? []) : [];
  return (
    <section className="card flex flex-col gap-3.5 p-[22px]">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[17px] font-semibold">SOP source</h2>
        {index && <StatusPill>{index.documents} documents</StatusPill>}
      </div>
      <div className="flex flex-col gap-1.5 text-sm leading-[21px] text-body">
        <span>Google Drive: AI Project Demo Docs / SOPs</span>
        <span>{status ? indexLabel(index) : "Could not reach the server to read the index."}</span>
        <span className="text-muted">
          Resync reads only the files changed since the last one, builds a new index, then swaps it in. The
          assistant keeps answering meanwhile.
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className="btn-primary" onClick={() => resync(false)} disabled={busy || !status}>
          {busy ? "Resyncing..." : "Resync SOPs"}
        </button>
        <button
          type="button"
          className="text-sm font-medium text-brand underline-offset-2 hover:underline disabled:cursor-not-allowed disabled:text-muted"
          onClick={() => resync(true)}
          disabled={busy || !status}
          title="Read and embed every file again"
        >
          Full resync
        </button>
      </div>
      <div aria-live="polite" className="flex flex-col gap-1 text-[13px]">
        {running && <span className="text-muted">{resyncProgress(job)}</span>}
        {job?.status === "done" && <span className="text-ok">{job.message}</span>}
        {skipped.length > 0 && <span className="text-muted">Skipped: {skipped.join(", ")}</span>}
        {job?.status === "failed" && (
          <p role="alert" className="text-danger-dark">
            {job.message ?? "The resync failed."} The previous index is still in use.
          </p>
        )}
        {error && (
          <p role="alert" className="text-danger-dark">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
