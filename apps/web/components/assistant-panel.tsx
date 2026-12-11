"use client";

import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { ArrowRightIcon, ChatIcon, ChevronRightIcon } from "@/components/icons";
import { ask, blocks, citedSources, historyOf, type Inline, type Message, type Source } from "@/lib/assistant";
import { getChat, NO_MESSAGES, startAnswer, subscribeChat } from "@/lib/chat-store";
import type { SopStatus } from "@/lib/sop";

function Bubble({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-col gap-2.5 rounded-xl bg-canvas px-3.5 py-3">{children}</div>;
}

function SourceLink({ source, tag }: { source: Source | null; tag: string }) {
  const className =
    "inline-block whitespace-nowrap rounded-md bg-brand-50 px-1.5 py-px text-xs font-semibold text-brand";
  const label = source?.section ? `${source.title}, ${source.section}` : (source?.title ?? tag);
  return source?.link ? (
    <a href={source.link} target="_blank" rel="noreferrer" title={label} className={`${className} hover:underline`}>
      {tag}
    </a>
  ) : (
    <span title={label} className={className}>
      {tag}
    </span>
  );
}

function Parts({ parts }: { parts: Inline[] }) {
  return parts.map((p, i) =>
    p.kind === "bold" ? (
      <strong key={i} className="font-semibold">
        {p.text}
      </strong>
    ) : p.kind === "cite" ? (
      <Fragment key={i}>
        {" "}
        <SourceLink source={p.source} tag={p.tag} />
      </Fragment>
    ) : (
      <Fragment key={i}>{p.text}</Fragment>
    ),
  );
}

function Answer({ message }: { message: Message }) {
  const sources = message.sources ?? [];
  const cited = citedSources(message);
  return (
    <Bubble>
      {message.text ? (
        blocks(message.text, sources).map((b, i) =>
          b.kind === "list" ? (
            <ul key={i} className="flex list-disc flex-col gap-1 pl-5">
              {b.items.map((item, j) => (
                <li key={j}>
                  <Parts parts={item} />
                </li>
              ))}
            </ul>
          ) : (
            <p key={i}>
              <Parts parts={b.parts} />
            </p>
          ),
        )
      ) : message.pending ? (
        <span className="text-muted" role="status">
          {message.sources ? "Writing the answer…" : "Searching the SOPs…"}
        </span>
      ) : null}
      {message.error ? (
        <span role="alert" className="text-danger">
          {message.error}
        </span>
      ) : null}
      {cited.length > 0 && !message.pending ? (
        <div className="flex flex-col gap-1 border-t border-line pt-2">
          <span className="eyebrow">SOURCES</span>
          {cited.map((s) => (
            <span key={s.tag} className="flex items-baseline gap-2 text-[13px]">
              <SourceLink source={s} tag={s.tag} />
              <span className="text-muted">{s.section ?? s.title}</span>
            </span>
          ))}
        </div>
      ) : null}
    </Bubble>
  );
}

/** The SOP assistant side panel: a chat that answers from the SOPs and links each cited section. */
export function AssistantPanel({
  defaultOpen = false,
  firstName,
}: {
  defaultOpen?: boolean;
  firstName?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const messages = useSyncExternalStore(subscribeChat, getChat, () => NO_MESSAGES);
  const [question, setQuestion] = useState("");
  const [documents, setDocuments] = useState<number | null | undefined>(undefined);
  const busy = messages.at(-1)?.pending === true;
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, open]);

  useEffect(() => {
    if (!open || documents !== undefined) return;
    fetch("/api/backend/sop/status", { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<SopStatus>) : null))
      .then((status) => setDocuments(status?.active?.documents ?? null))
      .catch(() => setDocuments(null));
  }, [open, documents]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    const history = historyOf(messages);
    setQuestion("");
    await ask(text, history, startAnswer(text));
  }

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
            {documents === null
              ? "Answers from the SOPs folder"
              : `Answers from the SOPs folder · ${documents ?? "…"} documents`}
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

      <div
        className="flex flex-1 flex-col gap-3.5 overflow-y-auto p-5 text-sm leading-[21px]"
        aria-live="polite"
        aria-busy={busy}
      >
        <Bubble>
          Welcome to Kestrel Lane{firstName ? `, ${firstName}` : ""}. I answer from the company SOPs and show
          which section each answer comes from.
        </Bubble>
        {messages.map((m, i) =>
          m.role === "user" ? (
            <div key={i} className="max-w-[85%] self-end rounded-xl bg-brand px-3.5 py-2.5 text-white">
              {m.text}
            </div>
          ) : (
            <Answer key={i} message={m} />
          ),
        )}
        <div ref={end} />
      </div>

      <form className="flex gap-2 border-t border-line px-5 py-4" onSubmit={send}>
        <label htmlFor="ask" className="sr-only">
          Ask the assistant
        </label>
        <input
          id="ask"
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={1000}
          placeholder="Ask about how we work"
          className="field text-sm"
          autoComplete="off"
        />
        <button
          type="submit"
          aria-label="Send"
          disabled={busy || !question.trim()}
          className="flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg bg-brand text-white disabled:cursor-default disabled:opacity-50"
        >
          <ArrowRightIcon className="size-[18px]" />
        </button>
      </form>
    </aside>
  );
}
