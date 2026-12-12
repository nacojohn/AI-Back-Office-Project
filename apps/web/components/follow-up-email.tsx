"use client";

import { useState } from "react";

import { advance, ProgressCard, startProgress, type Progress } from "@/components/ai-progress";
import { SourceLink } from "@/components/citations";
import { draftFollowUp, emailText, mailtoHref, writerName, type FollowUp } from "@/lib/flags";

/** "Draft follow-up email" on a flag (docs/sop-links.md, 5b): the one email the SOP steps
 *  call for first, drafted by the answer model, to copy or open in the person's own email
 *  app. The app never sends it. The latest draft is kept on the flag. */
export function FollowUpEmail({ id, initial }: { id: string; initial: FollowUp | null }) {
  const [email, setEmail] = useState(initial);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function draft(again: boolean) {
    setProgress(startProgress());
    setError(null);
    setCopied(false);
    const result = await draftFollowUp(id, again, (event) => setProgress((p) => (p ? advance(p, event) : p)));
    if (result.ok) setEmail(result.followUp);
    else setError(result.error);
    setProgress(null);
  }

  async function copy() {
    if (!email) return;
    try {
      await navigator.clipboard.writeText(emailText(email));
      setCopied(true);
    } catch {
      setError("Couldn't copy. Select the text and copy it instead.");
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {!email && !progress && (
        <button type="button" onClick={() => draft(false)} className="btn-secondary self-start">
          Draft follow-up email
        </button>
      )}
      {progress && (
        <ProgressCard
          progress={progress}
          title={email ? "Drafting the email again" : "Drafting the follow-up email"}
          task="drafting the email"
        />
      )}
      {error && (
        <p role="alert" className="flex flex-wrap items-center gap-x-3 text-[13px] text-danger-dark">
          {error}
          {!progress && (
            <button type="button" onClick={() => draft(true)} className="cursor-pointer font-semibold text-brand">
              Try again
            </button>
          )}
        </p>
      )}

      {email && (
        <section aria-labelledby={`email-${id}`} className="flex flex-col gap-3 rounded-[10px] border border-line px-4 py-3.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 id={`email-${id}`} className="text-sm font-semibold">
              Follow-up email
            </h3>
            <span className="text-xs text-muted">Not sent: copy it, or open it in your email app</span>
          </div>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-muted">To</dt>
            <dd>
              {email.to}{" "}
              <span className="text-xs text-muted">({email.to_kind === "vendor" ? "vendor" : "colleague"})</span>
            </dd>
            <dt className="text-muted">Subject</dt>
            <dd className="font-semibold">{email.subject}</dd>
          </dl>
          <p className="whitespace-pre-line rounded-lg bg-subtle px-3.5 py-3 text-sm leading-[21px] text-body">
            {email.body}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={copy} className="btn-secondary">
              {copied ? "Copied" : "Copy"}
            </button>
            <a href={mailtoHref(email)} className="btn-secondary">
              Open in email app
            </a>
            <button
              type="button"
              onClick={() => draft(true)}
              disabled={progress !== null}
              className="cursor-pointer px-2 text-sm font-semibold text-brand disabled:cursor-default disabled:opacity-60"
            >
              Draft again
            </button>
          </div>
          <p className="flex flex-wrap items-center gap-x-1.5 text-xs text-muted">
            Follows{" "}
            {email.sources.map((s) => (
              <SourceLink key={s.tag} source={s} tag={s.tag} />
            ))}{" "}
            · drafted by {writerName(email.model)}. Check the facts before sending.
          </p>
        </section>
      )}
    </div>
  );
}
