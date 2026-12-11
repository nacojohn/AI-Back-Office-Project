/** The SOP index and its resync (docs/assistant.md, batch 4b). Shared by the Admin page and tests. */

import type { UploadJob } from "@/lib/upload";

export type SopFile = { title: string; code: string | null; link: string | null; chunks: number };

export type SopIndex = {
  id: string;
  encoder: string;
  documents: number;
  sections: number;
  built_at: string;
  files: SopFile[];
};

export type ResyncJob = Omit<UploadJob, "result"> & {
  result: {
    full_asked?: boolean;
    full?: boolean;
    full_reason?: string | null;
    changed?: string[];
    new?: string[];
    unchanged?: number;
    removed?: string[];
    skipped?: string[];
    documents?: number;
    sections?: number;
  };
};

/** Requests to AI providers today (UTC): {"gemini": {"embed": 112, "generate": 14}}. */
export type Usage = Record<string, Record<string, number>>;

/** "312 of 1,000 texts embedded today": the free tier's daily limit counts texts. */
export function usageLabel(usage: Usage | undefined): { embed: string; generate: string } {
  const gemini = usage?.gemini ?? {};
  const answers = gemini.generate ?? 0;
  return {
    embed: `${(gemini.embed ?? 0).toLocaleString("en-US")} of 1,000 texts embedded today`,
    generate: `${answers.toLocaleString("en-US")} ${answers === 1 ? "answer" : "answers"} today`,
  };
}

export type SopStatus = {
  encoder: string;
  active: SopIndex | null;
  latest?: ResyncJob | null; // Admins only
  generator?: string; // Admins only: the Gemini model that writes answers
  usage?: Usage; // Admins only: today's requests (UTC)
};

export type StartResyncResult = { ok: true; job: ResyncJob } | { ok: false; error: string };

const OFFLINE = "Could not reach the server. Check your connection and try again.";

/** Starts a resync: changed files only, or every file when `full`. */
export async function startResync(full = false, fetchFn: typeof fetch = fetch): Promise<StartResyncResult> {
  let res: Response;
  try {
    res = await fetchFn(`/api/backend/sop/resync${full ? "?full=true" : ""}`, { method: "POST" });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: (await res.json()) as ResyncJob };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 401) return { ok: false, error: "Your session ended. Sign in again." };
  if (res.status === 403) return { ok: false, error: "Only an Admin can resync the SOPs." };
  return { ok: false, error: `Starting the resync failed (error ${res.status}). Try again.` };
}

/** One resync's progress, or the latest one's when id is omitted (null if none yet). */
export async function getResyncJob(id?: string, fetchFn: typeof fetch = fetch): Promise<ResyncJob | null> {
  const res = await fetchFn(`/api/backend/sop/resync/jobs/${id ? encodeURIComponent(id) : "latest"}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Reading the resync failed (error ${res.status}).`);
  return (await res.json()) as ResyncJob | null;
}

/** "Last resync Dec 9, 4:10 PM UTC · 112 sections indexed", or why there is no index. */
export function indexLabel(index: SopIndex | null): string {
  if (!index) return "Not indexed yet. Resync to build the index.";
  const built = new Date(index.built_at).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
  });
  return `Last resync ${built} UTC · ${index.sections.toLocaleString("en-US")} sections indexed`;
}

/** Progress while a resync runs. */
export function resyncProgress(job: ResyncJob): string {
  const message = job.message ?? "Resyncing";
  return job.progress_total && job.progress_done < job.progress_total
    ? `${message} · ${job.progress_done} of ${job.progress_total}`
    : message;
}
