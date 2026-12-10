import Link from "next/link";

import { AssistantPanel } from "@/components/assistant-panel";
import { SeverityPill } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { requireUser } from "@/lib/auth/session";
import { company, transactions } from "@/lib/mock-data";

const types = ["All types", "Bill", "BillPayment", "Expense", "Invoice", "Payment", "Deposit"];
const ranges = ["Last 30 days", "This month", "Last 12 months"];

export default async function TransactionsPage() {
  const user = await requireUser();
  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col gap-6 px-10 py-8">
        <PageHeader
          title="Transactions"
          subtitle={`Read from the QuickBooks sandbox · ${company.transactionCount} transactions · synced ${company.lastSync}`}
          actions={
            <>
              {user.access === "admin" && (
                <Link href="/upload" className="btn-secondary">
                  Upload file
                </Link>
              )}
              <button type="button" className="btn-primary">
                Run full scan
              </button>
            </>
          }
        />

        <form className="flex flex-wrap items-end gap-3">
          <div className="flex flex-[1_1_260px] flex-col gap-1.5">
            <label htmlFor="search" className="text-[13px] font-medium text-body">
              Search
            </label>
            <input id="search" type="search" placeholder="Vendor, customer or reference" className="field text-sm" />
          </div>
          <div className="flex flex-[0_1_180px] flex-col gap-1.5">
            <label htmlFor="type" className="text-[13px] font-medium text-body">
              Type
            </label>
            <select id="type" className="field px-2.5 text-sm">
              {types.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </div>
          <div className="flex flex-[0_1_180px] flex-col gap-1.5">
            <label htmlFor="range" className="text-[13px] font-medium text-body">
              Date range
            </label>
            <select id="range" className="field px-2.5 text-sm">
              {ranges.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </select>
          </div>
          <label className="flex h-11 items-center gap-2 text-sm text-body">
            <input type="checkbox" className="size-[18px] accent-brand" />
            Flagged only
          </label>
        </form>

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
              {transactions.map((t) => (
                <tr key={t.ref}>
                  <td>{t.date}</td>
                  <td>{t.type}</td>
                  <th scope="row" className="font-medium">{t.party}</th>
                  <td>{t.category}</td>
                  <td className="!text-right">{t.amount}</td>
                  <td>{t.ref}</td>
                  <td>{t.enteredBy}</td>
                  <td>
                    {t.approvedBy.length > 0 ? (
                      t.approvedBy.map((name) => <div key={name}>{name}</div>)
                    ) : t.type === "Bill" ? (
                      <span className="text-muted">Pending</span>
                    ) : null}
                  </td>
                  <td>
                    {t.flag ? (
                      <Link href="/flags" className="no-underline">
                        <SeverityPill severity={t.flag.severity} size="sm">
                          {t.flag.severity === "high" ? "High" : "Medium"} · {t.flag.label}
                        </SeverityPill>
                      </Link>
                    ) : (
                      <span className="text-[13px] text-muted">None</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
          <span>Showing 1 to 10 of {company.transactionCount} · Back Office never changes QuickBooks</span>
          <div className="flex gap-2">
            <button type="button" className="btn-secondary font-normal">
              Previous
            </button>
            <button type="button" className="btn-secondary font-normal">
              Next
            </button>
          </div>
        </div>
      </main>
      <AssistantPanel />
    </>
  );
}
