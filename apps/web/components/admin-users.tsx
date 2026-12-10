"use client";

import { useActionState, useState, useTransition } from "react";

import {
  createInviteAction,
  resetPasswordAction,
  type InviteState,
  type ResetState,
} from "@/app/actions/admin";
import type { OpenInvite, UserSummary } from "@/lib/auth/core";

function formatWhen(iso: string | null): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  const today = new Date();
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  if (d.toDateString() === today.toDateString()) return `Today ${time}`;
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function ResetPasswordButton({ user }: { user: UserSummary }) {
  const [state, action, pending] = useActionState<ResetState, FormData>(resetPasswordAction, {});
  const [confirming, setConfirming] = useState(false);

  if (state.password) {
    return (
      <div className="flex flex-col gap-1 text-[13px]">
        <span className="text-muted">New password for {user.fullName || user.email}, shown once:</span>
        <code className="select-all rounded bg-subtle px-2 py-1 font-mono text-sm text-ink">{state.password}</code>
      </div>
    );
  }
  if (!confirming) {
    return (
      <button type="button" onClick={() => setConfirming(true)} className="cursor-pointer text-[13px] font-medium text-brand hover:text-brand-dark">
        Reset password
      </button>
    );
  }
  return (
    <form action={action} className="flex flex-wrap items-center gap-2 text-[13px]">
      <input type="hidden" name="userId" value={user.id} />
      <span className="text-muted">Sign them out and set a new password?</span>
      <button type="submit" disabled={pending} className="cursor-pointer font-semibold text-danger">
        {pending ? "Resetting..." : "Reset"}
      </button>
      <button type="button" onClick={() => setConfirming(false)} className="cursor-pointer text-muted">
        Cancel
      </button>
      {state.error && <span className="text-danger">{state.error}</span>}
    </form>
  );
}

export function UsersPanel({
  users,
  invites,
  currentUserId,
}: {
  users: UserSummary[];
  invites: OpenInvite[];
  currentUserId: string;
}) {
  const [created, setCreated] = useState<InviteState | null>(null);
  const [pending, startTransition] = useTransition();

  return (
    <section className="card flex flex-col gap-3.5 p-[22px]">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[17px] font-semibold">Users</h2>
        <button
          type="button"
          disabled={pending}
          onClick={() => startTransition(async () => setCreated(await createInviteAction()))}
          className="btn-secondary px-3.5 disabled:opacity-60"
        >
          {pending ? "Creating..." : "New invite code"}
        </button>
      </div>
      <div className="overflow-x-auto rounded-[10px] border border-line-soft">
        <table className="data-table min-w-[380px] [&_td]:py-2.5 [&_th]:py-2.5">
          <thead>
            <tr>
              <th scope="col" className="w-[40%]">NAME</th>
              <th scope="col" className="w-[16%]">ACCESS</th>
              <th scope="col" className="w-[20%]">LAST SIGN-IN</th>
              <th scope="col"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id}>
                <th scope="row" className="font-medium">
                  {u.fullName || u.email}
                  <div className="text-[13px] font-normal text-muted">{u.email}</div>
                </th>
                <td>{u.access === "admin" ? "Admin" : "Staff"}</td>
                <td>{formatWhen(u.lastSignInAt)}</td>
                <td>{u.id !== currentUserId && <ResetPasswordButton user={u} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {created?.code && (
        <p role="status" className="rounded-lg bg-ok-bg px-3 py-2 text-[13px] text-ok">
          New invite code <strong className="font-mono">{created.code}</strong>, single use, expires{" "}
          {formatDate(created.expiresAt!)}.
        </p>
      )}
      <span className="text-[13px] text-muted">
        {invites.length === 0
          ? "No open invite codes."
          : `Open invite codes: ${invites
              .map((i) => `${i.code} (expires ${formatDate(i.expiresAt)})`)
              .join(", ")}. Each works once.`}
      </span>
    </section>
  );
}
