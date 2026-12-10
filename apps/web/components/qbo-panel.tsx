"use client";

import { useActionState } from "react";

import { disconnectQboAction, type DisconnectState } from "@/app/actions/qbo";
import { RESULT_MESSAGES, type ConnectResult, type QboStatus } from "@/lib/qbo";

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

function Pill({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  const tone = ok ? "bg-ok-bg text-ok" : "bg-[#f2f4f7] text-body";
  return <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${tone}`}>{children}</span>;
}

/** QuickBooks panel on the Admin page: the connected company, or a button to connect one. */
export function QboPanel({ status, result }: { status: QboStatus | null; result?: ConnectResult }) {
  const [state, disconnect, pending] = useActionState<DisconnectState>(disconnectQboAction, {});
  const message = result ? RESULT_MESSAGES[result] : null;
  const connected = status?.connected === true;

  return (
    <section className="card flex flex-col gap-3.5 p-[22px]">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[17px] font-semibold">QuickBooks</h2>
        <Pill ok={connected}>{connected ? "Connected" : "Not connected"}</Pill>
      </div>

      {message && (
        <p role="status" className={`text-sm leading-[21px] ${message.ok ? "text-ok" : "text-danger"}`}>
          {message.text}
        </p>
      )}

      <div className="flex flex-col gap-1.5 text-sm leading-[21px] text-body">
        {status === null && <span className="text-danger">The backend is unreachable, so the connection is unknown.</span>}
        {status?.connected === true && (
          <>
            <span>
              {status.company_name || "Unnamed company"} · {status.environment} company
            </span>
            <span>
              Connected {formatDate(status.connected_at)}
              {status.connected_by ? ` by ${status.connected_by}` : ""}
            </span>
          </>
        )}
        {status?.connected === false && (
          <span>Connect the {status.environment} company that uploads are written to.</span>
        )}
        <span className="text-muted">Review is read only. Only Upload and Reset write to QuickBooks.</span>
      </div>

      {state.error && <p className="text-sm text-danger">{state.error}</p>}

      {status !== null && (
        <div className="flex flex-wrap gap-2.5">
          <a href="/api/qbo/connect" className={connected ? "btn-secondary" : "btn-primary"}>
            {connected ? "Reconnect" : "Connect QuickBooks"}
          </a>
          {connected && (
            <form action={disconnect}>
              <button type="submit" className="btn-secondary" disabled={pending}>
                {pending ? "Disconnecting…" : "Disconnect"}
              </button>
            </form>
          )}
        </div>
      )}
    </section>
  );
}
