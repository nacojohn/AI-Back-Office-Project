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

/** Texts embedded today by one encoder: "312 of 1,000 texts embedded today" for Gemini, whose
 *  free tier's daily limit counts texts, or "40 texts embedded today" for OpenAI. */
export function embedLabel(usage: Usage | undefined, name: EncoderName = "gemini"): string {
  const n = (usage?.[name]?.embed ?? 0).toLocaleString("en-US");
  return name === "gemini" ? `${n} of 1,000 texts embedded today` : `${n} texts embedded today`;
}

export type EncoderName = "gemini" | "openai";

export type EncoderOption = {
  name: EncoderName;
  label: string; // "OpenAI"
  model: string; // "text-embedding-3-small", as an index records it
  available: boolean; // its API key is set on the server
  detail: string;
};

/** Usage is counted per provider; an answer model is named by its writer. */
const PROVIDER: Record<AnswerModelName, string> = { gemini: "gemini", claude: "anthropic" };

/** "14 answers today" for one answer model. */
export function answersLabel(usage: Usage | undefined, name: AnswerModelName): string {
  const n = usage?.[PROVIDER[name]]?.generate ?? 0;
  return `${n.toLocaleString("en-US")} ${n === 1 ? "answer" : "answers"} today`;
}

export type AnswerModelName = "gemini" | "claude";

export type AnswerModel = {
  name: AnswerModelName;
  label: string; // "Claude Haiku"
  model: string; // "claude-haiku-5-5"
  available: boolean; // its API key is set on the server
  detail: string;
};

export type SopStatus = {
  encoder: string;
  active: SopIndex | null;
  latest?: ResyncJob | null; // Admins only
  encoders?: { chosen: EncoderName; options: EncoderOption[] }; // Admins only
  answer_models?: { chosen: AnswerModelName; options: AnswerModel[] }; // Admins only
  usage?: Usage; // Admins only: today's requests (UTC)
};

export type ChooseResult = { ok: true } | { ok: false; error: string };

export type EncoderResult = { ok: true; job: ResyncJob | null } | { ok: false; error: string };

/** Saves the Admin's encoder. When the active index was built with another, the backend starts
 *  the full resync that rebuilds it and returns that job; otherwise job is null. */
export async function setEncoder(name: EncoderName, fetchFn: typeof fetch = fetch): Promise<EncoderResult> {
  let res: Response;
  try {
    res = await fetchFn("/api/backend/sop/encoder", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name }),
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true, job: ((await res.json()) as { job: ResyncJob | null }).job };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 403) return { ok: false, error: "Only an Admin can change the encoder." };
  return { ok: false, error: `Saving the encoder failed (error ${res.status}). Try again.` };
}

/** Saves the Admin's answer model; the other, if its key is set, is the backup. */
export async function setAnswerModel(name: AnswerModelName, fetchFn: typeof fetch = fetch): Promise<ChooseResult> {
  let res: Response;
  try {
    res = await fetchFn("/api/backend/assistant/answer-model", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name }),
    });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (res.ok) return { ok: true };
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return { ok: false, error: detail };
  if (res.status === 403) return { ok: false, error: "Only an Admin can change the answer model." };
  return { ok: false, error: `Saving the answer model failed (error ${res.status}). Try again.` };
}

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
