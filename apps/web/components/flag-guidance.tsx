"use client";

import { useEffect, useState } from "react";

import { advance, ProgressCard, startProgress, type Progress } from "@/components/ai-progress";
import { Parts, SourceLink } from "@/components/citations";
import { inline } from "@/lib/assistant";
import { explainFlag, writerName, type Explanation } from "@/lib/flags";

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
  const [progress, setProgress] = useState<Progress | null>(() => (initial?.current ? null : startProgress()));
  const [error, setError] = useState<string | null>(null);

  async function write(again: boolean) {
    setProgress(startProgress());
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
      {progress && (
        <ProgressCard
          progress={progress}
          title={explanation ? "Writing the explanation again" : "Writing the explanation from the SOPs"}
          task="writing the explanation and next steps"
        />
      )}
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
