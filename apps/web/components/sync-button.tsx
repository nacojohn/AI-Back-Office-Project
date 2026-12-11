"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { getSyncJob, startSync, type SyncJob } from "@/lib/transactions";
import { formatCount, isFinished } from "@/lib/upload";

const POLL_MS = 2000;

/** Brings the cached copy of QuickBooks up to date, then reloads the page's data.
 *  The sync runs on the server, so leaving the page doesn't stop it. */
export function SyncButton({ latest, disabled }: { latest: SyncJob | null; disabled?: boolean }) {
  const router = useRouter();
  const [job, setJob] = useState<SyncJob | null>(latest && !isFinished(latest) ? latest : null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const jobId = job?.id;
  const running = job !== null && !isFinished(job);
  useEffect(() => {
    if (!jobId || !running) return;
    const timer = setInterval(() => {
      getSyncJob(jobId)
        .then((next) => {
          if (!next) return;
          setJob(next);
          if (next.status === "done") router.refresh();
          if (next.status === "failed") setError(next.message ?? "The sync failed.");
        })
        .catch(() => {}); // a missed poll is retried on the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, running, router]);

  async function sync() {
    setStarting(true);
    setError(null);
    const result = await startSync();
    setStarting(false);
    if (result.ok) setJob(result.job);
    else setError(result.error);
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button type="button" className="btn-secondary" onClick={sync} disabled={disabled || starting || running}>
        {starting || running ? "Syncing..." : "Sync now"}
      </button>
      <span aria-live="polite" className="text-[13px] text-muted">
        {running
          ? job.progress_total
            ? `${job.message ?? "Syncing"} · ${formatCount(job.progress_done)} of ${formatCount(job.progress_total)}`
            : (job.message ?? "Syncing")
          : job?.status === "done"
            ? job.message
            : null}
      </span>
      {error && (
        <p role="alert" className="max-w-[360px] text-right text-[13px] text-danger-dark">
          {error}
        </p>
      )}
    </div>
  );
}
