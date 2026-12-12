import Link from "next/link";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityLabel, SeverityPill } from "@/components/badges";
import { FlagGuidance } from "@/components/flag-guidance";
import { FlagReview } from "@/components/flag-review";
import { FollowUpEmail } from "@/components/follow-up-email";
import { ScanButton } from "@/components/scan-button";
import type { User } from "@/lib/auth/core";
import { requireUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import {
  FLAG_STATUSES,
  canDismiss,
  STATUS_LABEL,
  formatDay,
  inboxHref,
  listPath,
  parseInbox,
  recordLabel,
  recordLines,
  type FlagDetail,
  type FlagPage,
  type FlagRecord,
  type FlagsSummary,
} from "@/lib/flags";
import { formatMoney } from "@/lib/upload";

/** A FastAPI answer, or null when the backend can't be reached or refuses. */
async function fetchJson<T>(user: User, path: string): Promise<T | null> {
  try {
    const res = await callBackend(user, path);
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

/** What the related records are to the flagged one, by check. */
const RELATED_HEADING: Record<string, string> = {
  duplicate_payment: "Original",
  split_under_limit: "Same vendor, same week",
  missing_approval: "The bill it pays",
  weekend_payment: "The bill it pays",
};

function RecordCard({ heading, record, flagged = false }: { heading: string; record: FlagRecord; flagged?: boolean }) {
  return (
    <div
      className={`flex flex-col gap-2 rounded-[10px] p-4 text-sm ${
        flagged ? "border-2 border-danger-border" : "border border-line"
      }`}
    >
      <span className={`eyebrow ${flagged ? "text-danger" : ""}`}>{heading.toUpperCase()}</span>
      <span className="font-semibold">{recordLabel(record)}</span>
      {recordLines(record).map((line, i) => (
        <span key={i}>{line}</span>
      ))}
      {record.state && (
        <span className={`font-medium ${record.deleted || record.state.startsWith("Unpaid") ? "text-warn" : "text-ok"}`}>
          {record.state}
        </span>
      )}
    </div>
  );
}

function reviewLine(flag: FlagDetail): string {
  const how = flag.trigger === "event" ? "Found by event check" : "Found by full scan";
  const kind = flag.method === "statistics" ? "statistics" : "rule";
  const parts = [`${how} (${kind}) · ${formatDay(flag.created_at)}`];
  if (flag.reviewed_at) {
    const verb = flag.status === "dismissed" ? "Dismissed" : "Confirmed";
    parts.push(`${verb}${flag.reviewed_by ? ` by ${flag.reviewed_by}` : ""} on ${formatDay(flag.reviewed_at)}`);
  }
  return parts.join(" · ");
}

function Detail({ flag, access }: { flag: FlagDetail; access: "admin" | "staff" }) {
  const heading = RELATED_HEADING[flag.rule_id] ?? "Related";
  return (
    <article className="card flex min-w-0 flex-[2_1_520px] flex-col gap-5 p-6">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityPill severity={flag.severity} />
          {flag.status !== "open" && (
            <span className="rounded-full bg-line-soft px-2.5 py-1 text-xs font-semibold text-body">
              {STATUS_LABEL[flag.status]}
            </span>
          )}
          <span className="text-[13px] text-muted">{reviewLine(flag)}</span>
        </div>
        <h2 className="font-display text-2xl font-semibold leading-[30px]">{flag.title}</h2>
        {flag.other_flags.length > 0 && (
          <p className="text-[13px] text-muted">
            Also flagged:{" "}
            {flag.other_flags.map((o, i) => (
              <span key={o.id}>
                {i > 0 && ", "}
                <Link href={inboxHref(o.status, o.id)}>{o.title}</Link>
                {o.status !== "open" && ` (${STATUS_LABEL[o.status].toLowerCase()})`}
              </span>
            ))}
          </p>
        )}
      </header>

      <FlagGuidance key={flag.id} id={flag.id} reason={flag.reason} initial={flag.explanation}>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <RecordCard heading="Flagged" record={flag.record} flagged />
          {flag.related.map((r) => (
            <RecordCard key={`${r.qbo_type}-${r.qbo_id}`} heading={heading} record={r} />
          ))}
        </div>

        {flag.citations.map((c) => (
          <blockquote
            key={c.tag}
            className="flex flex-col gap-1.5 rounded-[10px] border border-line-soft bg-subtle px-4 py-3.5"
          >
            <span className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-xs font-semibold text-brand">
                {c.tag}
                {c.section ? ` · ${c.section.replace(/^Section \d+:\s*/, "")}` : ""}
              </span>
              {c.link && (
                <a href={c.link} target="_blank" rel="noreferrer" className="text-xs">
                  Open SOP
                </a>
              )}
            </span>
            {c.text ? (
              <span className="whitespace-pre-line text-sm leading-[21px] text-body">{c.text}</span>
            ) : (
              <span className="text-sm text-muted">This section isn&rsquo;t in the SOP index. An Admin can resync the SOPs.</span>
            )}
          </blockquote>
        ))}
      </FlagGuidance>

      {flag.review_note && (
        <p className="rounded-[10px] border border-line px-4 py-3 text-sm">
          <span className="font-semibold">{flag.status === "dismissed" ? "Reason: " : "Note: "}</span>
          {flag.review_note}
        </p>
      )}

      <FollowUpEmail key={`email-${flag.id}`} id={flag.id} initial={flag.follow_up} />

      <FlagReview
        key={`${flag.id}-${flag.status}`}
        id={flag.id}
        status={flag.status}
        canDismiss={canDismiss(flag.severity, access)}
      />
    </article>
  );
}

export default async function FlagsPage({ searchParams }: PageProps<"/flags">) {
  const user = await requireUser();
  const inbox = parseInbox(await searchParams);
  const [list, summary] = await Promise.all([
    fetchJson<FlagPage>(user, listPath(inbox)),
    fetchJson<FlagsSummary>(user, "flags/summary"),
  ]);
  const selectedId = inbox.id ?? list?.items[0]?.id ?? null;
  const detail = selectedId ? await fetchJson<FlagDetail>(user, `flags/${selectedId}`) : null;
  const pages = list ? Math.ceil(list.total / list.page_size) : 0;

  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-5 px-10 py-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <h1 className="font-display text-[30px] font-semibold leading-[38px]">Flags</h1>
          <div className="flex flex-wrap items-start gap-4">
            <nav aria-label="Flag status" className="flex gap-1 rounded-[10px] bg-line-soft p-1">
              {FLAG_STATUSES.map((s) => (
                <Link
                  key={s}
                  href={inboxHref(s)}
                  aria-current={s === inbox.status ? "page" : undefined}
                  className={`flex h-9 items-center rounded-lg px-3.5 text-sm no-underline ${
                    s === inbox.status ? "bg-white font-semibold text-ink hover:text-ink" : "text-body hover:text-ink"
                  }`}
                >
                  {STATUS_LABEL[s]} {list?.counts[s] ?? ""}
                </Link>
              ))}
            </nav>
            <ScanButton latest={summary?.latest_scan ?? null} variant="secondary" />
          </div>
        </div>

        {!list ? (
          <p role="alert" className="text-sm text-danger-dark">
            Could not load the flags. Check that the backend is running, then reload the page.
          </p>
        ) : list.total === 0 ? (
          <div className="card flex flex-col gap-1 p-6 text-sm">
            <span className="font-semibold">No {STATUS_LABEL[inbox.status].toLowerCase()} flags.</span>
            <span className="text-muted">
              {inbox.status === "open"
                ? "Run a full scan to check every transaction against the SOPs."
                : "Flags appear here once they are reviewed."}
            </span>
          </div>
        ) : (
          <div className="flex flex-wrap items-start gap-5">
            <section aria-label={`${STATUS_LABEL[inbox.status]} flags`} className="flex min-w-0 flex-[1_1_300px] flex-col gap-3">
              <div className="card overflow-hidden">
                {list.items.map((f) => {
                  const active = f.id === selectedId;
                  return (
                    <Link
                      key={f.id}
                      href={inboxHref(inbox.status, f.id, inbox.page)}
                      aria-current={active ? "true" : undefined}
                      className={`flex flex-col gap-1 border-b border-[#f2f4f7] px-4 py-3.5 text-ink no-underline last:border-b-0 hover:text-ink ${
                        active ? "bg-brand-50 shadow-[inset_3px_0_0_var(--color-brand)]" : "hover:bg-subtle"
                      }`}
                    >
                      <span className="flex justify-between gap-2">
                        <SeverityLabel severity={f.severity} />
                        <span className="text-xs text-muted">{formatDay(f.date)}</span>
                      </span>
                      <span className="text-sm font-semibold">{f.title}</span>
                      <span className="text-[13px] text-muted">
                        {[f.party, f.amount ? formatMoney(f.amount) : null, f.txn_id].filter(Boolean).join(" · ")}
                      </span>
                    </Link>
                  );
                })}
              </div>
              {pages > 1 && (
                <nav aria-label="Pages" className="flex items-center justify-between text-sm">
                  {inbox.page > 1 ? <Link href={inboxHref(inbox.status, null, inbox.page - 1)}>Previous</Link> : <span />}
                  <span className="text-muted">
                    Page {inbox.page} of {pages}
                  </span>
                  {inbox.page < pages ? <Link href={inboxHref(inbox.status, null, inbox.page + 1)}>Next</Link> : <span />}
                </nav>
              )}
            </section>

            {detail ? (
              <Detail flag={detail} access={user.access} />
            ) : (
              <p className="card flex-[2_1_520px] p-6 text-sm text-muted">This flag could not be found.</p>
            )}
          </div>
        )}
      </main>
      <AssistantPanel />
    </>
  );
}
