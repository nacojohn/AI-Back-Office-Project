"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { answersLabel, setAnswerModel, type AnswerModelName, type SopStatus } from "@/lib/sop";

/** The Admin "Models" panel's choice of which model writes assistant answers. The other
 *  one, when its key is set, answers a question the chosen one can't start. */
export function AnswerModelChoice({ status }: { status: SopStatus | null }) {
  const router = useRouter();
  const models = status?.answer_models;
  const [chosen, setChosen] = useState<AnswerModelName | undefined>(models?.chosen);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!models) {
    return <span className="text-sm text-muted">Could not reach the server to read the answer model.</span>;
  }

  async function choose(name: AnswerModelName) {
    const before = chosen;
    setChosen(name);
    setSaving(true);
    setError(null);
    const result = await setAnswerModel(name);
    setSaving(false);
    if (result.ok) router.refresh();
    else {
      setChosen(before);
      setError(result.error);
    }
  }

  const backup = models.options.find((o) => o.name !== chosen && o.available);
  return (
    <fieldset className="flex flex-col gap-2" disabled={saving}>
      <legend className="pb-1.5 text-sm font-medium">Model for assistant answers</legend>
      {models.options.map((o) => (
        <label
          key={o.name}
          className={`flex items-start gap-2.5 rounded-[10px] border border-field p-3 text-sm has-[:checked]:border-2 has-[:checked]:border-brand has-[:checked]:bg-brand-50 ${
            o.available ? "" : "opacity-60"
          }`}
        >
          <input
            type="radio"
            name="answer-model"
            value={o.name}
            checked={chosen === o.name}
            disabled={!o.available}
            onChange={() => choose(o.name)}
            className="mt-px size-[18px] accent-brand"
          />
          <span className="flex flex-col gap-0.5">
            <span className="font-semibold">
              {o.label} <span className="font-normal text-muted">· {o.model}</span>
            </span>
            <span className="text-muted">
              {o.detail}
              {o.available ? ` · ${answersLabel(status?.usage, o.name)}` : ""}
            </span>
          </span>
        </label>
      ))}
      <span className="text-[13px] text-muted">
        {backup
          ? `If the chosen model can't start an answer, ${backup.label} writes it.`
          : "No backup: only one model has its API key set."}
      </span>
      {error ? (
        <span role="alert" className="text-[13px] text-danger">
          {error}
        </span>
      ) : null}
    </fieldset>
  );
}
