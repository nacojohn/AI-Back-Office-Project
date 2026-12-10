"use client";

import { useState } from "react";

/** Reset confirmation. UI only: the button enables when CLEAR is typed but does nothing yet. */
export function ResetForm() {
  const [value, setValue] = useState("");
  const armed = value === "CLEAR";
  return (
    <form
      className="flex flex-[1_1_360px] flex-wrap items-end gap-2.5"
      onSubmit={(e) => e.preventDefault()}
    >
      <div className="flex flex-[1_1_180px] flex-col gap-1.5">
        <label htmlFor="confirm" className="text-sm font-medium">
          Type CLEAR to confirm
        </label>
        <input
          id="confirm"
          type="text"
          autoComplete="off"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          className="field text-sm"
        />
      </div>
      <button
        type="submit"
        disabled={!armed}
        className={`h-11 rounded-lg px-4 text-sm font-semibold ${
          armed ? "cursor-pointer bg-danger text-white" : "cursor-not-allowed bg-[#fee4e2] text-danger-dark"
        }`}
      >
        Reset QuickBooks data
      </button>
    </form>
  );
}
