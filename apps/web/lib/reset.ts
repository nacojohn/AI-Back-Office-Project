/** Reset QuickBooks data (docs/upload.md, "Reset"). Shared by the Admin page and tests. */

export const CONFIRM_WORD = "CLEAR";

export type ResetFailure = { type: string; id: string; date: string | null; problem: string };

export type ResetJob = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  progress_done: number;
  progress_total: number;
  message: string | null;
  result: {
    found?: number;
    deleted?: number;
    deleted_by_type?: Record<string, number>;
    failed?: number;
    failures?: ResetFailure[];
    flags_deleted?: number;
    labels_deleted?: number;
    cached_deleted?: number;
  };
  created_at: string;
  updated_at: string;
};

export type StartResult = { ok: true; job: ResetJob } | { ok: false; error: string };

const OFFLINE = "Could not reach the server. Check your connection and try again.";

/** Starts the reset. The backend checks the confirmation word too. */
export async function startReset(confirm: string, fetchFn: typeof fetch = fetch): Promise<StartResult> {
  if (confirm !== CONFIRM_WORD) return { ok: false, error: `Type ${CONFIRM_WORD} to confirm.` };
  let res: Response;
  try {
    res = await fetchFn("/api/backend/reset", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ confirm }),
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: (await res.json()) as ResetJob };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 401 || res.status === 403) return { ok: false, error: "Only an Admin can reset. Sign in again and retry." };
  return { ok: false, error: `Starting the reset failed (error ${res.status}). Try again.` };
}

/** One reset's progress, or the latest reset's when id is omitted (null if none yet). */
export async function getResetJob(id?: string, fetchFn: typeof fetch = fetch): Promise<ResetJob | null> {
  const res = await fetchFn(`/api/backend/reset/jobs/${id ? encodeURIComponent(id) : "latest"}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Reading the reset failed (error ${res.status}).`);
  return (await res.json()) as ResetJob | null;
}
