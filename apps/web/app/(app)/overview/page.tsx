import Link from "next/link";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityPill } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { ScanButton } from "@/components/scan-button";
import type { User } from "@/lib/auth/core";
import { requireUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import { formatDay, inboxHref, severityLine, type FlagPage, type FlagsSummary } from "@/lib/flags";
import { syncedLabel, type SyncStatus } from "@/lib/transactions";
import { formatCount, formatMoney } from "@/lib/upload";

async function fetchJson<T>(user: User, path: string): Promise<T | null> {
  try {
    const res = await callBackend(user, path);
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

function scanLine(summary: FlagsSummary | null): { value: string; detail: string } {
  const scan = summary?.latest_scan;
  if (!scan) return { value: "Never", detail: "Run a full scan to check every transaction" };
  if (scan.status === "queued" || scan.status === "running") return { value: "Running", detail: scan.message ?? "" };
  if (scan.status === "failed") return { value: "Failed", detail: scan.message ?? "Run it again" };
  return { value: formatDay(scan.updated_at), detail: scan.message ?? "" };
}

export default async function OverviewPage() {
  const user = await requireUser();
  const firstName = (user.fullName || user.email).split(/[\s@]/)[0];
  const [summary, open, status] = await Promise.all([
    fetchJson<FlagsSummary>(user, "flags/summary"),
    fetchJson<FlagPage>(user, "flags?status=open&page_size=4"),
    fetchJson<SyncStatus>(user, "sync/status"),
  ]);
  const scan = scanLine(summary);
  const stats = [
    {
      label: "Open flags",
      value: summary ? formatCount(summary.counts.open) : "–",
      detail: summary ? severityLine(summary.open_by_severity) : "",
    },
    {
      label: "Transactions reviewed",
      value: summary ? formatCount(summary.cached) : "–",
      detail: "In the cached copy of QuickBooks",
    },
    { label: "Last full scan", ...scan },
    {
      label: "Bills held from the payment run",
      value: summary ? formatCount(summary.held_bills) : "–",
      detail: "Unpaid bills with an open High flag (FIN-10)",
    },
  ];
  const subtitle = !status
    ? "QuickBooks sandbox"
    : status.connected
      ? `${status.company_name || "QuickBooks sandbox"} · ${syncedLabel(status.synced_through, new Date())}`
      : "QuickBooks is not connected. An Admin connects it on the Admin page.";

  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-7 px-10 py-8">
        <PageHeader
          title={`Good morning, ${firstName}`}
          subtitle={subtitle}
          actions={<ScanButton latest={summary?.latest_scan ?? null} disabled={!status?.connected} />}
        />

        <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
          {stats.map((s) => (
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
          {!open || open.items.length === 0 ? (
            <p className="px-5 py-4 text-sm text-muted">
              {open ? "No open flags." : "Could not load the flags."}
            </p>
          ) : (
            open.items.map((f) => (
              <Link
                key={f.id}
                href={inboxHref("open", f.id)}
                className="flex flex-wrap items-center gap-x-4 gap-y-3 border-b border-[#f2f4f7] px-5 py-4 text-ink no-underline last:border-b-0 hover:bg-subtle hover:text-ink"
              >
                <SeverityPill severity={f.severity} />
                <span className="flex flex-[1_1_280px] flex-col gap-0.5">
                  <span className="text-[15px] font-semibold">{f.title}</span>
                  <span className="text-[13px] text-muted">
                    {[f.party, formatDay(f.date), f.sop].filter(Boolean).join(" · ")}
                  </span>
                </span>
                <span className="text-[15px] font-semibold">{f.amount ? formatMoney(f.amount) : ""}</span>
              </Link>
            ))
          )}
        </section>
      </main>
      <AssistantPanel defaultOpen firstName={firstName} />
    </>
  );
}
