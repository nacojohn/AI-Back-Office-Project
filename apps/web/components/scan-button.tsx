"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { getScanJob, startScan, type ScanJob } from "@/lib/flags";
import { isFinished } from "@/lib/upload";

const POLL_MS = 2000;

/** Runs a full scan (sync with QuickBooks, then every check) and reloads the page's
 *  data when it ends. The scan runs on the server, so leaving the page doesn't stop it. */
export function ScanButton({
  latest,
  disabled,
  variant = "primary",
}: {
  latest: ScanJob | null;
  disabled?: boolean;
  variant?: "primary" | "secondary";
}) {
  const router = useRouter();
  const [job, setJob] = useState<ScanJob | null>(latest && !isFinished(latest) ? latest : null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const jobId = job?.id;
  const running = job !== null && !isFinished(job);
  useEffect(() => {
    if (!jobId || !running) return;
    const timer = setInterval(() => {
      getScanJob(jobId)
        .then((next) => {
          if (!next) return;
          setJob(next);
          if (next.status === "done") router.refresh();
          if (next.status === "failed") setError(next.message ?? "The scan failed.");
        })
        .catch(() => {}); // a missed poll is retried on the next tick
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [jobId, running, router]);

  async function scan() {
    setStarting(true);
    setError(null);
    const result = await startScan();
    setStarting(false);
    if (result.ok) setJob(result.job);
    else setError(result.error);
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button
        type="button"
        className={variant === "primary" ? "btn-primary" : "btn-secondary"}
        onClick={scan}
        disabled={disabled || starting || running}
      >
        {starting || running ? "Scanning..." : "Run full scan"}
      </button>
      <span aria-live="polite" className="max-w-[360px] text-right text-[13px] text-muted">
        {running ? (job.message ?? "Scanning") : job?.status === "done" ? job.message : null}
      </span>
      {error && (
        <p role="alert" className="max-w-[360px] text-right text-[13px] text-danger-dark">
          {error}
        </p>
      )}
    </div>
  );
}
