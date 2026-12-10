import Link from "next/link";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityPill } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { requireUser } from "@/lib/auth/session";
import { company, openFlags, overviewStats } from "@/lib/mock-data";

export default async function OverviewPage() {
  const user = await requireUser();
  const firstName = (user.fullName || user.email).split(/[\s@]/)[0];
  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-7 px-10 py-8">
        <PageHeader
          title={`Good morning, ${firstName}`}
          subtitle={`${company.name} · QuickBooks sandbox connected · Last sync ${company.lastSync}`}
          actions={
            <button type="button" className="btn-primary">
              Run full scan
            </button>
          }
        />

        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
          {overviewStats.map((s) => (
            <div key={s.label} className="card flex flex-col gap-2 p-5">
              <span className="text-[13px] text-muted">{s.label}</span>
              <span className="font-display text-[32px] font-semibold">{s.value}</span>
              <span className="text-[13px] text-muted">{s.detail}</span>
            </div>
          ))}
        </div>

        <section className="card overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-5 py-[18px]">
            <h2 className="text-[17px] font-semibold">Needs attention</h2>
            <Link href="/flags" className="text-sm font-medium">
              View all flags
            </Link>
          </div>
          {openFlags.slice(0, 4).map((f) => (
            <Link
              key={f.id}
              href={`/flags?id=${f.id}`}
              className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-[#f2f4f7] px-5 py-4 text-ink no-underline last:border-b-0 hover:bg-subtle hover:text-ink"
            >
              <SeverityPill severity={f.severity} />
              <span className="flex flex-[1_1_280px] flex-col gap-0.5">
                <span className="text-[15px] font-semibold">{f.title}</span>
                <span className="text-[13px] text-muted">{f.context}</span>
              </span>
              <span className="text-[15px] font-semibold">{f.amount}</span>
            </Link>
          ))}
        </section>
      </main>
      <AssistantPanel defaultOpen firstName={firstName} />
    </>
  );
}
