"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { reviewFlag, type FlagStatus, type ReviewAction } from "@/lib/flags";

/** Confirm or dismiss an open flag (FIN-10, Section 5), or reopen a reviewed one.
 *  Only an Admin, standing in for the Controller, dismisses a High flag. */
export function FlagReview({ id, status, canDismiss }: { id: string; status: FlagStatus; canDismiss: boolean }) {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<ReviewAction | null>(null);

  async function act(action: ReviewAction) {
    setBusy(action);
    setError(null);
    const result = await reviewFlag(id, action, note);
    setBusy(null);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    setNote("");
    router.refresh();
  }

  if (status !== "open") {
    return (
      <div className="flex flex-col gap-2">
        <div>
          <button type="button" className="btn-secondary" onClick={() => act("reopen")} disabled={busy !== null}>
            {busy ? "Reopening..." : "Reopen"}
          </button>
        </div>
        {error && (
          <p role="alert" className="text-[13px] text-danger-dark">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <form className="flex flex-col gap-2.5" onSubmit={(e) => e.preventDefault()}>
      <label htmlFor={`note-${id}`} className="text-sm font-medium">
        Note or reason
      </label>
      <textarea
        id={`note-${id}`}
        rows={2}
        maxLength={1000}
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder={canDismiss ? "Required to dismiss. Optional when confirming." : "Optional."}
        className="resize-y rounded-lg border border-field px-3 py-2.5 text-sm"
      />
      <div className="flex flex-wrap gap-2.5">
        <button type="button" className="btn-primary" onClick={() => act("confirm")} disabled={busy !== null}>
          {busy === "confirm" ? "Confirming..." : "Confirm"}
        </button>
        {canDismiss && (
          <button type="button" className="btn-secondary" onClick={() => act("dismiss")} disabled={busy !== null}>
            {busy === "dismiss" ? "Dismissing..." : "Dismiss"}
          </button>
        )}
      </div>
      {!canDismiss && (
        <p className="text-[13px] text-muted">
          Only an Admin can dismiss a High flag: FIN-10, Section 5 leaves it to the Controller.
        </p>
      )}
      {error && (
        <p role="alert" className="text-[13px] text-danger-dark">
          {error}
        </p>
      )}
    </form>
  );
}
