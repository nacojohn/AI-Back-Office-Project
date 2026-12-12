"use client";

import { useEffect, useState } from "react";

import { SourceLink } from "@/components/citations";
import type { Source } from "@/lib/assistant";
import { writerName, type ProgressEvent } from "@/lib/flags";

/** What the server has reported so far while a model writes for a flag. */
export type Progress = {
  startedAt: number;
  sources: Source[] | null; // the sections sent, once chosen
  attempts: { model: string | null; failed: string | null }[]; // each model tried, in order
};

export function startProgress(): Progress {
  return { startedAt: Date.now(), sources: null, attempts: [] };
}

export function advance(progress: Progress, event: ProgressEvent | { type: "done" }): Progress {
  if (event.type === "sections") return { ...progress, sources: event.sources };
  if (event.type === "writing") return { ...progress, attempts: [...progress.attempts, { model: event.model, failed: null }] };
  if (event.type === "failed") {
    const attempts = progress.attempts.slice();
    const last = attempts.at(-1);
    if (last) attempts[attempts.length - 1] = { ...last, failed: event.message };
    return { ...progress, attempts };
  }
  return progress;
}

/** "Gemini's free tier is busy or used up for now." from a long message. */
function firstSentence(text: string): string {
  const end = text.search(/[.!?](\s|$)/);
  return end > 0 ? text.slice(0, end + 1) : text;
}

export function Spinner() {
  return (
    <span
      aria-hidden
      className="inline-block size-3.5 shrink-0 animate-spin rounded-full border-2 border-brand-100 border-t-brand"
    />
  );
}

function Step({ state, children }: { state: "done" | "now" | "failed" | "next"; children: React.ReactNode }) {
  const mark =
    state === "now" ? (
      <Spinner />
    ) : (
      <span
        aria-hidden
        className={`inline-flex size-3.5 shrink-0 items-center justify-center text-[11px] font-bold leading-none ${
          state === "done" ? "text-ok" : state === "failed" ? "text-danger" : "text-field"
        }`}
      >
        {state === "done" ? "✓" : state === "failed" ? "✕" : "○"}
      </span>
    );
  return (
    <li className={`flex items-start gap-2 ${state === "next" ? "text-muted" : "text-body"}`}>
      <span className="mt-[3px] flex">{mark}</span>
      <span>{children}</span>
    </li>
  );
}

/** The steps of the writing, as they happen, with the time so far. `title` says what is
 *  being written; `task` finishes "Claude Haiku is reading them and ...". */
export function ProgressCard({ progress, title, task }: { progress: Progress; title: string; task: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - progress.startedAt) / 1000));
  const current = progress.attempts.at(-1);
  const writing = current && !current.failed ? current : null;
  const slowGemini = writing?.model?.startsWith("gemini") && seconds >= 15;

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex flex-col gap-2.5 rounded-[10px] border border-line-soft bg-subtle px-4 py-3.5"
    >
      <div className="flex items-center justify-between gap-3 text-sm font-semibold">
        <span className="flex items-center gap-2">
          <Spinner />
          {title}
        </span>
        <span className="text-xs font-normal tabular-nums text-muted">{seconds}s</span>
      </div>
      <ol className="flex flex-col gap-1.5 text-[13px] leading-5">
        <Step state={progress.sources ? "done" : "now"}>
          {progress.sources ? (
            <>
              Chose {progress.sources.length} SOP sections:{" "}
              {progress.sources.map((s, i) => (
                <span key={s.tag}>
                  {i > 0 && " "}
                  <SourceLink source={s} tag={s.tag} />
                </span>
              ))}
            </>
          ) : (
            "Choosing the SOP sections for this flag"
          )}
        </Step>
        {progress.attempts.map((a, i) =>
          a.failed ? (
            <Step key={i} state="failed">
              {writerName(a.model)} couldn&rsquo;t: {firstSentence(a.failed)} Trying the other model.
            </Step>
          ) : (
            <Step key={i} state="now">
              {writerName(a.model)} is reading them and {task}
            </Step>
          ),
        )}
        {progress.sources && progress.attempts.length === 0 && <Step state="now">Starting the answer model</Step>}
        <Step state="next">Checking it against the sections sent</Step>
      </ol>
      {slowGemini && <p className="text-xs text-muted">Gemini&rsquo;s free tier can take a minute when it is busy.</p>}
    </div>
  );
}
