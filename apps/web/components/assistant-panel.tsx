"use client";

import { useState } from "react";

import { SourceTag } from "@/components/badges";
import { ArrowRightIcon, ChatIcon, ChevronRightIcon } from "@/components/icons";
import { onboarding } from "@/lib/mock-data";

function Bubble({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-col gap-2.5 rounded-xl bg-canvas px-3.5 py-3">{children}</div>;
}

function ChecklistItem({ label, done = false }: { label: string; done?: boolean }) {
  return (
    <label className="flex items-start gap-2.5">
      <input type="checkbox" defaultChecked={done} className="mt-0.5 size-[18px] accent-brand" />
      <span>{label}</span>
    </label>
  );
}

/** Onboarding assistant side panel. UI only: messages are static sample content. */
export function AssistantPanel({
  defaultOpen = false,
  firstName,
}: {
  defaultOpen?: boolean;
  firstName?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);

  if (!open) {
    return (
      <aside
        aria-label="Onboarding assistant, collapsed"
        className="sticky top-0 flex h-screen w-16 shrink-0 flex-col items-center gap-2.5 border-l border-line bg-white py-5"
      >
        <button
          type="button"
          aria-label="Open onboarding assistant"
          onClick={() => setOpen(true)}
          className="flex size-11 cursor-pointer items-center justify-center rounded-[10px] bg-brand-50 text-brand"
        >
          <ChatIcon className="size-[22px]" />
        </button>
        <span className="text-[11px] font-semibold tracking-[0.06em] text-brand [writing-mode:vertical-rl]">
          ASSISTANT
        </span>
      </aside>
    );
  }

  return (
    <aside
      aria-label="Onboarding assistant"
      className="sticky top-0 flex h-screen w-[380px] shrink-0 flex-col border-l border-line bg-white"
    >
      <div className="flex items-center justify-between border-b border-line px-5 py-[18px]">
        <div className="flex flex-col gap-0.5">
          <span className="text-[15px] font-semibold">Onboarding assistant</span>
          <span className="text-xs text-muted">
            Answers from the SOPs folder · {onboarding.documentCount} documents
          </span>
        </div>
        <button
          type="button"
          aria-label="Collapse assistant"
          onClick={() => setOpen(false)}
          className="flex size-11 cursor-pointer items-center justify-center rounded-lg border border-line bg-white text-body"
        >
          <ChevronRightIcon className="size-[18px]" />
        </button>
      </div>

      <div className="flex flex-1 flex-col gap-3.5 overflow-y-auto p-5 text-sm leading-[21px]">
        <Bubble>
          Welcome to Kestrel Lane{firstName ? `, ${firstName}` : ""}. I answer from the company SOPs
          and show which section each answer comes from.
        </Bubble>
        <Bubble>
          <span>What will you be working on?</span>
          <div className="flex flex-wrap gap-2">
            {onboarding.roles.map((role) => (
              <button
                key={role}
                type="button"
                className={`min-h-9 rounded-full border px-3 text-[13px] ${
                  role === onboarding.chosenRole
                    ? "border-brand bg-brand-50 font-medium text-brand"
                    : "border-field bg-white text-body"
                }`}
              >
                {role}
              </button>
            ))}
          </div>
        </Bubble>
        <div className="self-end rounded-xl bg-brand px-3.5 py-2.5 text-white">
          {onboarding.chosenRole}
        </div>
        <Bubble>
          <span>{onboarding.intro}</span>
          <span className="eyebrow">DAY 1</span>
          {onboarding.day1.map((item, i) => (
            <ChecklistItem key={item} label={item} done={i === 0} />
          ))}
          <span className="eyebrow">WEEK 1</span>
          {onboarding.week1.map((item) => (
            <ChecklistItem key={item} label={item} />
          ))}
          <SourceTag>{onboarding.source}</SourceTag>
        </Bubble>
      </div>

      <form className="flex gap-2 border-t border-line px-5 py-4" onSubmit={(e) => e.preventDefault()}>
        <label htmlFor="ask" className="sr-only">
          Ask the assistant
        </label>
        <input id="ask" type="text" placeholder="Ask about how we work" className="field text-sm" />
        <button
          type="submit"
          aria-label="Send"
          className="flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg bg-brand text-white"
        >
          <ArrowRightIcon className="size-[18px]" />
        </button>
      </form>
    </aside>
  );
}
