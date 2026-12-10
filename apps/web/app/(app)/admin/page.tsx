import { StatusPill } from "@/components/badges";
import { ResetForm } from "@/components/reset-form";
import { company, onboarding, users } from "@/lib/mock-data";

function Panel({ title, badge, action, children }: {
  title: string;
  badge?: React.ReactNode;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="card flex flex-col gap-3.5 p-[22px]">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[17px] font-semibold">{title}</h2>
        {badge}
        {action}
      </div>
      {children}
    </section>
  );
}

const encoders = [
  { name: "gemini-embedding-001", detail: "Primary · free tier · 312 of 1,000 requests used today", selected: true },
  { name: "OpenAI text-embedding-3-small", detail: "Backup · paid per token · spend limit $5 a month", selected: false },
];

export default function AdminPage() {
  return (
    <main className="flex min-w-0 max-w-[1180px] flex-1 flex-col gap-5 px-10 py-8">
      <h1 className="font-display text-[30px] font-semibold leading-[38px]">Admin settings</h1>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Panel title="QuickBooks" badge={<StatusPill>Connected</StatusPill>}>
          <div className="flex flex-col gap-1.5 text-sm leading-[21px] text-body">
            <span>{company.name} · sandbox company</span>
            <span>Last sync {company.lastSync} · {company.transactionCount} transactions</span>
            <span>Event checks on: Bill, BillPayment, Expense</span>
            <span className="text-muted">Review is read only. Only Upload and Reset write to QuickBooks.</span>
          </div>
          <div className="flex flex-wrap gap-2.5">
            <button type="button" className="btn-secondary">Sync now</button>
            <button type="button" className="btn-secondary">Reconnect</button>
          </div>
        </Panel>

        <Panel title="SOP source" badge={<StatusPill>{onboarding.documentCount} documents</StatusPill>}>
          <div className="flex flex-col gap-1.5 text-sm leading-[21px] text-body">
            <span>Google Drive: AI Project Demo Docs / SOPs</span>
            <span>Last resync Dec 9, 4:10 PM · 236 sections indexed</span>
            <span className="text-muted">
              Resync builds a new index from every file, then swaps it in. The assistant keeps answering meanwhile.
            </span>
          </div>
          <div>
            <button type="button" className="btn-primary">Resync SOPs</button>
          </div>
        </Panel>

        <Panel title="Models">
          <fieldset className="flex flex-col gap-2">
            <legend className="pb-1.5 text-sm font-medium">Encoder for SOP search</legend>
            {encoders.map((e) => (
              <label
                key={e.name}
                className="flex items-start gap-2.5 rounded-[10px] border border-field p-3 text-sm has-[:checked]:border-2 has-[:checked]:border-brand has-[:checked]:bg-brand-50"
              >
                <input type="radio" name="enc" defaultChecked={e.selected} className="mt-px size-[18px] accent-brand" />
                <span className="flex flex-col gap-0.5">
                  <span className="font-semibold">{e.name}</span>
                  <span className="text-muted">{e.detail}</span>
                </span>
              </label>
            ))}
            <span className="text-[13px] text-muted">Switching encoders runs a full SOP resync.</span>
          </fieldset>
          <div className="flex flex-col gap-0.5 text-sm">
            <span className="font-medium">Generator</span>
            <span className="text-muted">
              Gemini Flash, free tier. Writes flag explanations, assistant answers and email drafts.
            </span>
          </div>
        </Panel>

        <Panel title="Users" action={<button type="button" className="btn-secondary px-3.5">New invite code</button>}>
          <div className="overflow-x-auto rounded-[10px] border border-line-soft">
            <table className="data-table min-w-[380px] [&_td]:py-2.5 [&_th]:py-2.5">
              <thead>
                <tr>
                  <th scope="col" className="w-[44%]">NAME</th>
                  <th scope="col" className="w-[22%]">ACCESS</th>
                  <th scope="col">LAST SIGN-IN</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.name}>
                    <th scope="row" className="font-medium">{u.name}</th>
                    <td>{u.access}</td>
                    <td>{u.lastSignIn}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <span className="text-[13px] text-muted">
            Open invite code: KLS-9VTD-2026, single use, expires Dec 17.
          </span>
        </Panel>
      </div>

      <section className="card flex flex-wrap items-end justify-between gap-x-8 gap-y-4 border-danger-border p-[22px]">
        <div className="flex flex-[1_1_380px] flex-col gap-1.5">
          <h2 className="text-[17px] font-semibold text-danger">Reset QuickBooks data</h2>
          <p className="text-sm leading-[21px] text-body">
            Deletes every transaction in the QuickBooks sandbox, plus the app&apos;s copy, flags and
            answer-key labels. It takes several minutes and cannot be undone.
          </p>
        </div>
        <ResetForm />
      </section>
    </main>
  );
}
