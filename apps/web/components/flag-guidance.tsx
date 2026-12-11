"use client";

import { useEffect, useState } from "react";

import { Parts, SourceLink } from "@/components/citations";
import { inline, type Source } from "@/lib/assistant";
import { explainFlag, writerName, type ExplainEvent, type Explanation } from "@/lib/flags";

/** What the server has reported so far while it writes. */
type Progress = {
  startedAt: number;
  sources: Source[] | null; // the sections sent, once chosen
  attempts: { model: string | null; failed: string | null }[]; // each model tried, in order
};

function advance(progress: Progress, event: ExplainEvent): Progress {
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

function Spinner() {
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

/** The steps of writing, as they happen, with the time so far. */
function ProgressCard({ progress, updating }: { progress: Progress; updating: boolean }) {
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
    <div role="status" aria-live="polite" className="flex flex-col gap-2.5 rounded-[10px] border border-line-soft bg-subtle px-4 py-3.5">
      <div className="flex items-center justify-between gap-3 text-sm font-semibold">
        <span className="flex items-center gap-2">
          <Spinner />
          {updating ? "Writing the explanation again" : "Writing the explanation from the SOPs"}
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
              {writerName(a.model)} is reading them and writing the explanation and next steps
            </Step>
          ),
        )}
        {progress.sources && progress.attempts.length === 0 && (
          <Step state="now">Starting the answer model</Step>
        )}
        <Step state="next">Checking every citation against the sections sent</Step>
      </ol>
      {slowGemini && (
        <p className="text-xs text-muted">Gemini&rsquo;s free tier can take a minute when it is busy.</p>
      )}
    </div>
  );
}

/** Grey lines where the steps will be, so the card doesn't jump when they arrive. */
function StepsPlaceholder() {
  return (
    <div aria-hidden className="flex flex-col gap-2.5 rounded-[10px] border border-brand-100 bg-brand-50/60 px-4 py-3.5">
      <span className="text-sm font-semibold text-muted">What should I do?</span>
      {["w-11/12", "w-4/5", "w-3/4", "w-2/3"].map((width) => (
        <span key={width} className={`h-3 animate-pulse rounded bg-brand-100 ${width}`} />
      ))}
    </div>
  );
}

/** A flag's explanation and "What should I do?" (docs/sop-links.md, 5a). The cached
 *  ones show at once; otherwise they are written on opening, with the check's own reason
 *  and the progress shown meanwhile. `children` (the records and SOP sections) go
 *  between the two. */
export function FlagGuidance({
  id,
  reason,
  initial,
  children,
}: {
  id: string;
  reason: string | null;
  initial: Explanation | null;
  children: React.ReactNode;
}) {
  const [explanation, setExplanation] = useState(initial);
  const [progress, setProgress] = useState<Progress | null>(() =>
    initial?.current ? null : { startedAt: Date.now(), sources: null, attempts: [] },
  );
  const [error, setError] = useState<string | null>(null);

  async function write(again: boolean) {
    setProgress({ startedAt: Date.now(), sources: null, attempts: [] });
    setError(null);
    const result = await explainFlag(id, again, (event) => setProgress((p) => (p ? advance(p, event) : p)));
    if (result.ok) setExplanation(result.explanation);
    else setError(result.error);
    setProgress(null);
  }

  useEffect(() => {
    if (initial?.current) return;
    let cancelled = false;
    explainFlag(id, false, (event) => {
      if (!cancelled) setProgress((p) => (p ? advance(p, event) : p));
    }).then((result) => {
      if (cancelled) return;
      if (result.ok) setExplanation(result.explanation);
      else setError(result.error);
      setProgress(null);
    });
    return () => {
      cancelled = true;
    };
  }, [id, initial]);

  const sources = explanation?.sources ?? [];
  const bySource = new Map(sources.map((s) => [s.tag, s]));
  return (
    <>
      {explanation ? (
        <p className="text-[15px] leading-6 text-body">
          <Parts parts={inline(explanation.text, sources)} />
        </p>
      ) : (
        reason && <p className="text-[15px] leading-6 text-body">{reason}</p>
      )}
      {progress && <ProgressCard progress={progress} updating={explanation !== null} />}
      {error && (
        <p role="alert" className="flex flex-wrap items-center gap-x-3 text-[13px] text-danger-dark">
          {error}
          <button type="button" onClick={() => write(false)} className="cursor-pointer font-semibold text-brand">
            Try again
          </button>
        </p>
      )}

      {children}

      {explanation && explanation.steps.length > 0 ? (
        <section
          aria-labelledby={`steps-${id}`}
          className="flex flex-col gap-2.5 rounded-[10px] border border-brand-100 bg-brand-50/60 px-4 py-3.5"
        >
          <h3 id={`steps-${id}`} className="text-sm font-semibold">
            What should I do?
          </h3>
          <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-sm leading-[21px] text-body">
            {explanation.steps.map((s, i) => (
              <li key={i}>
                {s.text} <SourceLink source={bySource.get(s.cite) ?? null} tag={s.cite} />
              </li>
            ))}
          </ol>
          <p className="flex flex-wrap items-center gap-x-3 text-xs text-muted">
            Written by {writerName(explanation.model)} from the SOPs. Check it against the records before acting.
            <button
              type="button"
              onClick={() => write(true)}
              disabled={progress !== null}
              className="cursor-pointer font-semibold text-brand disabled:cursor-default disabled:opacity-60"
            >
              Write again
            </button>
          </p>
        </section>
      ) : (
        progress && <StepsPlaceholder />
      )}
    </>
  );
}
