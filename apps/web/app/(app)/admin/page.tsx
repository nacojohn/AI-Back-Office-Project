import { UsersPanel } from "@/components/admin-users";
import { QboPanel } from "@/components/qbo-panel";
import { ResetForm } from "@/components/reset-form";
import { SopPanel } from "@/components/sop-panel";
import { listOpenInvites, listUsers, type User } from "@/lib/auth/core";
import { requireAdmin } from "@/lib/auth/session";
import { callBackend } from "@/lib/backend";
import { isConnectResult, type QboStatus } from "@/lib/qbo";
import { type SopStatus, usageLabel } from "@/lib/sop";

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

function encoders(embedded: string) {
  return [
    { name: "gemini-embedding-001", detail: `Primary · free tier · ${embedded}`, selected: true },
    { name: "OpenAI text-embedding-3-small", detail: "Backup · paid per token · spend limit $5 a month", selected: false },
  ];
}

/** The SOP index and the latest resync, or null when the backend can't be reached. */
async function sopStatus(admin: User): Promise<SopStatus | null> {
  try {
    const res = await callBackend(admin, "sop/status");
    return res.ok ? ((await res.json()) as SopStatus) : null;
  } catch {
    return null;
  }
}

/** The QuickBooks connection, or null when the backend can't be reached. */
async function qboStatus(admin: User): Promise<QboStatus | null> {
  try {
    const res = await callBackend(admin, "qbo/status");
    return res.ok ? ((await res.json()) as QboStatus) : null;
  } catch {
    return null;
  }
}

export default async function AdminPage({ searchParams }: PageProps<"/admin">) {
  const admin = await requireAdmin();
  const { qbo: param } = await searchParams;
  const result = typeof param === "string" ? param : undefined;
  const [users, invites, qbo, sop] = await Promise.all([
    listUsers(),
    listOpenInvites(),
    qboStatus(admin),
    sopStatus(admin),
  ]);
  const usage = usageLabel(sop?.usage);
  return (
    <main className="flex min-w-0 max-w-[1180px] flex-1 flex-col gap-5 px-10 py-8">
      <h1 className="font-display text-[30px] font-semibold leading-[38px]">Admin settings</h1>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <QboPanel status={qbo} result={isConnectResult(result) ? result : undefined} />

        <SopPanel status={sop} />

        <Panel title="Models">
          <fieldset className="flex flex-col gap-2">
            <legend className="pb-1.5 text-sm font-medium">Encoder for SOP search</legend>
            {encoders(usage.embed).map((e) => (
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
              {sop?.generator ?? "Gemini Flash"}, free tier · {usage.generate}. Writes assistant answers, flag
              explanations and email drafts.
            </span>
          </div>
        </Panel>

        <UsersPanel users={users} invites={invites} currentUserId={admin.id} />
      </div>

      <section className="card flex flex-wrap items-end justify-between gap-x-8 gap-y-4 border-danger-border p-[22px]">
        <div className="flex flex-[1_1_380px] flex-col gap-1.5">
          <h2 className="text-[17px] font-semibold text-danger">Reset QuickBooks data</h2>
          <p className="text-sm leading-[21px] text-body">
            Deletes every transaction in the connected QuickBooks company, including the sample data it
            came with, plus the app&apos;s flags, answer-key labels and cached copy. Vendors, customers and accounts
            stay. It takes several minutes and cannot be undone.
          </p>
        </div>
        <ResetForm />
      </section>
    </main>
  );
}
