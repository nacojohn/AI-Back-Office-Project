"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { embedLabel, setEncoder, type EncoderName, type SopStatus } from "@/lib/sop";

/** The Admin "Models" panel's choice of encoder for SOP search. Vectors from two encoders can't be
 *  mixed, so a switch rebuilds the whole index; the SOP source panel shows that resync, and the
 *  assistant keeps searching the old index until the new one is swapped in. */
export function EncoderChoice({ status }: { status: SopStatus | null }) {
  const router = useRouter();
  const encoders = status?.encoders;
  const [chosen, setChosen] = useState<EncoderName | undefined>(encoders?.chosen);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!encoders) {
    return <span className="text-sm text-muted">Could not reach the server to read the encoder.</span>;
  }

  async function choose(name: EncoderName) {
    const before = chosen;
    setChosen(name);
    setSaving(true);
    setError(null);
    const result = await setEncoder(name);
    setSaving(false);
    if (result.ok) router.refresh(); // the SOP source panel picks up the resync it started
    else {
      setChosen(before);
      setError(result.error);
    }
  }

  const active = status?.active?.encoder;
  const want = encoders.options.find((o) => o.name === chosen);
  const pending = active && want && active !== want.model;
  return (
    <fieldset className="flex flex-col gap-2" disabled={saving}>
      <legend className="pb-1.5 text-sm font-medium">Encoder for SOP search</legend>
      {encoders.options.map((o) => (
        <label
          key={o.name}
          className={`flex items-start gap-2.5 rounded-[10px] border border-field p-3 text-sm has-[:checked]:border-2 has-[:checked]:border-brand has-[:checked]:bg-brand-50 ${
            o.available ? "" : "opacity-60"
          }`}
        >
          <input
            type="radio"
            name="encoder"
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
              {o.available ? ` · ${embedLabel(status?.usage, o.name)}` : ""}
            </span>
          </span>
        </label>
      ))}
      <span className="text-[13px] text-muted">
        {pending
          ? `The assistant searches with ${active} until a resync with ${want.model} completes.`
          : "Switching encoders runs a full SOP resync."}
      </span>
      {error ? (
        <span role="alert" className="text-[13px] text-danger">
          {error}
        </span>
      ) : null}
    </fieldset>
  );
}
