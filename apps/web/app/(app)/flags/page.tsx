import Link from "next/link";
import { Suspense } from "react";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityLabel, SeverityPill } from "@/components/badges";
import { flagCounts, flagDetail, openFlags } from "@/lib/mock-data";

const tabs = [
  { label: "Open", count: flagCounts.open, selected: true },
  { label: "Confirmed", count: flagCounts.confirmed, selected: false },
  { label: "Dismissed", count: flagCounts.dismissed, selected: false },
];

function RecordCard({
  heading,
  record,
  flagged = false,
}: {
  heading: string;
  record: { label: string; lines: string[]; status: string };
  flagged?: boolean;
}) {
  return (
    <div
      className={`flex flex-col gap-2 rounded-[10px] p-4 text-sm ${
        flagged ? "border-2 border-danger-border" : "border border-line"
      }`}
    >
      <span className={`eyebrow ${flagged ? "text-danger" : ""}`}>{heading}</span>
      <span className="font-semibold">{record.label}</span>
      {record.lines.map((l) => (
        <span key={l}>{l}</span>
      ))}
      <span className={`font-medium ${flagged ? "text-warn" : "text-ok"}`}>{record.status}</span>
    </div>
  );
}

async function FlagsContent({ searchParams }: { searchParams: PageProps<"/flags">["searchParams"] }) {
  const { id } = await searchParams;
  const selected = openFlags.find((f) => f.id === id) ?? openFlags[0];
  const hasDetail = selected.id === openFlags[0].id;

  return (
    <>
        <div className="flex flex-wrap items-end justify-between gap-4">
          <h1 className="font-display text-[30px] font-semibold leading-[38px]">Flags</h1>
          <div role="tablist" aria-label="Flag status" className="flex gap-1 rounded-[10px] bg-line-soft p-1">
            {tabs.map((t) => (
              <button
                key={t.label}
                type="button"
                role="tab"
                aria-selected={t.selected}
                className={`h-9 rounded-lg px-3.5 text-sm ${
                  t.selected ? "bg-white font-semibold text-ink" : "text-body"
                }`}
              >
                {t.label} {t.count}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-start gap-5">
          <section aria-label="Open flags" className="card min-w-0 flex-[1_1_300px] overflow-hidden">
            {openFlags.map((f) => {
              const active = f.id === selected.id;
              return (
                <Link
                  key={f.id}
                  href={`/flags?id=${f.id}`}
                  aria-current={active ? "true" : undefined}
                  className={`flex flex-col gap-1 border-b border-[#f2f4f7] px-4 py-3.5 text-ink no-underline last:border-b-0 hover:text-ink ${
                    active ? "bg-brand-50 shadow-[inset_3px_0_0_var(--color-brand)]" : "hover:bg-subtle"
                  }`}
                >
                  <span className="flex justify-between gap-2">
                    <SeverityLabel severity={f.severity} />
                    <span className="text-xs text-muted">{f.date}</span>
                  </span>
                  <span className="text-sm font-semibold">{f.title}</span>
                  <span className="text-[13px] text-muted">{f.subject}</span>
                </Link>
              );
            })}
          </section>

          <article className="card flex min-w-0 flex-[2_1_520px] flex-col gap-5 p-6">
            <header className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <SeverityPill severity={selected.severity} />
                <span className="text-[13px] text-muted">
                  {hasDetail ? flagDetail.meta : `Flagged ${selected.date}`}
                </span>
              </div>
              <h2 className="font-display text-2xl font-semibold leading-[30px]">{selected.title}</h2>
              <p className="text-[15px] leading-6 text-body">
                {hasDetail
                  ? flagDetail.explanation
                  : `${selected.context}. Sample flag: the full explanation, related records and SOP guidance appear here once detection is built.`}
              </p>
            </header>

            {hasDetail && (
              <>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <RecordCard heading="ORIGINAL" record={flagDetail.original} />
                  <RecordCard heading="FLAGGED" record={flagDetail.flagged} flagged />
                </div>

                <blockquote className="flex flex-col gap-1.5 rounded-[10px] border border-line-soft bg-subtle px-4 py-3.5">
                  <span className="text-xs font-semibold text-brand">{flagDetail.citation.source}</span>
                  <span className="text-sm leading-[21px] text-body">&ldquo;{flagDetail.citation.quote}&rdquo;</span>
                </blockquote>

                <section className="flex flex-col gap-2 rounded-[10px] bg-brand-50 p-4">
                  <span className="text-sm font-semibold text-brand">What should I do?</span>
                  <ol className="flex list-decimal flex-col gap-1 pl-5 text-sm leading-[21px]">
                    {flagDetail.nextSteps.steps.map((s) => (
                      <li key={s}>{s}</li>
                    ))}
                  </ol>
                  <span className="text-xs font-semibold text-brand">From {flagDetail.nextSteps.source}</span>
                </section>
              </>
            )}

            <form className="flex flex-col gap-2.5">
              <label htmlFor="reason" className="text-sm font-medium">
                Note or reason
              </label>
              <textarea
                id="reason"
                rows={2}
                placeholder="Required to dismiss. Optional when confirming."
                className="resize-y rounded-lg border border-field px-3 py-2.5 text-sm"
              />
              <div className="flex flex-wrap gap-2.5">
                <button type="button" className="btn-primary">Confirm</button>
                <button type="button" className="btn-secondary">Dismiss</button>
                <button type="button" className="btn-secondary">Draft follow-up email</button>
              </div>
            </form>
          </article>
        </div>
    </>
  );
}

export default function FlagsPage({ searchParams }: PageProps<"/flags">) {
  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-5 px-10 py-8">
        <Suspense fallback={<p className="text-sm text-muted">Loading flags...</p>}>
          <FlagsContent searchParams={searchParams} />
        </Suspense>
      </main>
      <AssistantPanel />
    </>
  );
}
