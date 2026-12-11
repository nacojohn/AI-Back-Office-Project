import Link from "next/link";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityPill } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { ScanButton } from "@/components/scan-button";
import { SyncButton } from "@/components/sync-button";
import type { User } from "@/lib/auth/core";
import { requireUser } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import type { ScanJob } from "@/lib/flags";
import {
  RANGES,
  TXN_TYPES,
  backendPath,
  isFiltered,
  pageHref,
  parseFilters,
  ruleLabel,
  syncedLabel,
  type SyncStatus,
  type TxnItem,
  type TxnPage,
} from "@/lib/transactions";
import { formatCount, formatMoney } from "@/lib/upload";

/** A FastAPI answer, or null when the backend can't be reached or refuses. */
async function fetchJson<T>(user: User, path: string): Promise<T | null> {
  try {
    const res = await callBackend(user, path);
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

export default async function TransactionsPage({ searchParams }: PageProps<"/transactions">) {
  const user = await requireUser();
  const filters = parseFilters(await searchParams);
  const now = new Date();
  const [list, status, scan] = await Promise.all([
    fetchJson<TxnPage>(user, backendPath(filters, now)),
    fetchJson<SyncStatus>(user, "sync/status"),
    fetchJson<ScanJob>(user, "scan/jobs/latest"),
  ]);

  const subtitle = !status
    ? "Read from the QuickBooks sandbox"
    : status.connected
      ? `Read from ${status.company_name || "the QuickBooks sandbox"} · ${formatCount(status.cached)} transactions · ${syncedLabel(status.synced_through, now)}`
      : "QuickBooks is not connected. An Admin connects it on the Admin page.";
  const first = list && list.total > 0 ? (list.page - 1) * list.page_size + 1 : 0;
  const last = list ? Math.min(list.total, list.page * list.page_size) : 0;

  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-6 px-10 py-8">
        <PageHeader
          title="Transactions"
          subtitle={subtitle}
          actions={
            <>
              {user.access === "admin" && (
                <Link href="/upload" className="btn-secondary">
                  Upload file
                </Link>
              )}
              <SyncButton latest={status?.latest ?? null} disabled={!status?.connected} />
              <ScanButton latest={scan} disabled={!status?.connected} />
            </>
          }
        />

        <form method="get" action="/transactions" className="flex flex-wrap items-end gap-3">
          <div className="flex flex-[1_1_260px] flex-col gap-1.5">
            <label htmlFor="search" className="text-[13px] font-medium text-body">
              Search
            </label>
            <input
              id="search"
              name="q"
              type="search"
              defaultValue={filters.q}
              placeholder="Vendor, customer, reference or txn_id"
              className="field text-sm"
            />
          </div>
          <div className="flex flex-[0_1_180px] flex-col gap-1.5">
            <label htmlFor="type" className="text-[13px] font-medium text-body">
              Type
            </label>
            <select id="type" name="type" defaultValue={filters.type} className="field px-2.5 text-sm">
              <option value="">All types</option>
              {TXN_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-[0_1_180px] flex-col gap-1.5">
            <label htmlFor="range" className="text-[13px] font-medium text-body">
              Date range
            </label>
            <select id="range" name="range" defaultValue={filters.range} className="field px-2.5 text-sm">
              {Object.entries(RANGES).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <label className="flex h-11 items-center gap-2 text-sm text-body">
            <input type="checkbox" name="flagged" value="1" defaultChecked={filters.flagged} className="size-[18px] accent-brand" />
            Flagged only
          </label>
          <button type="submit" className="btn-secondary h-11">
            Apply
          </button>
          {isFiltered(filters) && (
            <Link href="/transactions" className="flex h-11 items-center text-sm">
              Clear
            </Link>
          )}
        </form>

        {!list ? (
          <p role="alert" className="rounded-xl border border-danger-border bg-danger-bg px-5 py-4 text-sm text-danger-dark">
            Could not load transactions. The server may be starting up; reload the page in a moment.
          </p>
        ) : list.total === 0 ? (
          <div className="card px-6 py-10 text-center text-sm text-body">
            {isFiltered(filters)
              ? "No transactions match these filters."
              : status?.connected
                ? "Nothing has been read from QuickBooks yet. Press Sync now to read its transactions."
                : "No transactions yet. QuickBooks must be connected first."}
          </div>
        ) : (
          <div className="card overflow-x-auto">
            <table className="data-table min-w-[1040px]">
              <thead>
                <tr>
                  <th scope="col">DATE</th>
                  <th scope="col">TYPE</th>
                  <th scope="col">VENDOR OR CUSTOMER</th>
                  <th scope="col">CATEGORY</th>
                  <th scope="col" className="!text-right">AMOUNT</th>
                  <th scope="col">REF NO.</th>
                  <th scope="col">ENTERED BY</th>
                  <th scope="col">APPROVED BY</th>
                  <th scope="col">FLAG</th>
                </tr>
              </thead>
              <tbody>
                {list.items.map((t) => (
                  <Row key={`${t.qbo_type}-${t.qbo_id}`} t={t} />
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
          <span>
            {list && list.total > 0
              ? `Showing ${formatCount(first)} to ${formatCount(last)} of ${formatCount(list.total)} · `
              : ""}
            Back Office never changes QuickBooks
          </span>
          {list && list.total > list.page_size && (
            <nav aria-label="Pages" className="flex gap-2">
              <PageLink href={pageHref(filters, list.page - 1)} enabled={list.page > 1}>
                Previous
              </PageLink>
              <PageLink href={pageHref(filters, list.page + 1)} enabled={last < list.total}>
                Next
              </PageLink>
            </nav>
          )}
        </div>
      </main>
      <AssistantPanel />
    </>
  );
}

function Row({ t }: { t: TxnItem }) {
  const flag = t.flags[0];
  const ref = t.ref_no ?? (t.linked_refs.length > 0 ? `Pays ${t.linked_refs.join(", ")}` : null);
  return (
    <tr>
      <td>{t.date ?? "—"}</td>
      <td>{t.type}</td>
      <th scope="row" className="font-medium">
        {t.party ?? "—"}
      </th>
      <td>{t.category}</td>
      <td className="!text-right">{t.amount ? formatMoney(t.amount) : "—"}</td>
      <td>{ref}</td>
      <td>{t.entered_by}</td>
      <td>
        {t.approved_by.map((name) => (
          <div key={name}>{name}</div>
        ))}
      </td>
      <td>
        {flag ? (
          <Link href="/flags" className="no-underline">
            <SeverityPill severity={flag.severity} size="sm">
              {flag.severity.charAt(0).toUpperCase() + flag.severity.slice(1)} · {ruleLabel(flag.rule_id)}
            </SeverityPill>
          </Link>
        ) : (
          <span className="text-[13px] text-muted">None</span>
        )}
      </td>
    </tr>
  );
}

function PageLink({ href, enabled, children }: { href: string; enabled: boolean; children: React.ReactNode }) {
  return enabled ? (
    <Link href={href} className="btn-secondary font-normal">
      {children}
    </Link>
  ) : (
    <span aria-disabled="true" className="btn-secondary cursor-not-allowed font-normal opacity-50">
      {children}
    </span>
  );
}
