/** The SOP assistant's chat (docs/assistant.md, batch 4c): asking, reading the streamed
 *  answer, and splitting its text into what the panel shows. Shared by the panel and tests. */

export type Source = {
  tag: string; // "FIN-01 §3"
  code: string | null;
  title: string;
  section: string | null;
  link: string | null;
};

export type AskEvent =
  | { type: "sources"; sources: Source[] }
  | { type: "text"; text: string }
  | { type: "end"; refused: boolean; cited: string[]; removed: number; model: string | null }
  | { type: "error"; message: string };

export type Turn = { role: "user" | "assistant"; text: string };

export type Message = {
  role: "user" | "assistant";
  text: string;
  sources?: Source[];
  cited?: string[];
  refused?: boolean;
  error?: string;
  pending?: boolean;
};

const OFFLINE = "Could not reach the server. Check your connection and try again.";
export const HISTORY_TURNS = 6;

/** The finished turns the backend gets as context: no errors, no answer still being written. */
export function historyOf(messages: Message[]): Turn[] {
  return messages
    .filter((m) => !m.pending && !m.error && m.text)
    .slice(-HISTORY_TURNS)
    .map((m) => ({ role: m.role, text: m.text }));
}

export async function errorOf(res: Response): Promise<string> {
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    detail = undefined;
  }
  if (typeof detail === "string") return detail;
  if (res.status === 401) return "Your session ended. Sign in again.";
  return `The assistant couldn't answer (error ${res.status}). Try again.`;
}

/** Asks a question and calls `onEvent` for each event of the streamed answer. A failure
 *  before the answer starts, or a dropped stream, arrives as an "error" event. */
export async function ask(
  question: string,
  history: Turn[],
  onEvent: (event: AskEvent) => void,
  fetchFn: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetchFn("/api/backend/assistant/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question, history }),
      signal,
    });
  } catch {
    if (!signal?.aborted) onEvent({ type: "error", message: OFFLINE });
    return;
  }
  if (!res.ok || !res.body) {
    onEvent({ type: "error", message: await errorOf(res) });
    return;
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffered = "";
  let ended = false;
  const emit = (line: string) => {
    if (!line.trim()) return;
    const event = JSON.parse(line) as AskEvent;
    if (event.type === "end" || event.type === "error") ended = true;
    onEvent(event);
  };
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffered += value;
      const lines = buffered.split("\n");
      buffered = lines.pop() ?? "";
      lines.forEach(emit);
    }
    emit(buffered);
  } catch {
    if (signal?.aborted) return;
  }
  if (!ended) onEvent({ type: "error", message: "The answer was cut off. Try again." });
}

/** Applies one event to the answer being written. */
export function applyEvent(answer: Message, event: AskEvent): Message {
  switch (event.type) {
    case "sources":
      return { ...answer, sources: event.sources };
    case "text":
      return { ...answer, text: answer.text + event.text };
    case "end":
      return { ...answer, pending: false, refused: event.refused, cited: event.cited };
    case "error":
      return { ...answer, pending: false, error: event.message };
  }
}

/** The sections an answer cites, in the order cited, with their links. */
export function citedSources(message: Message): Source[] {
  const byTag = new Map((message.sources ?? []).map((s) => [s.tag, s]));
  return (message.cited ?? []).flatMap((tag) => byTag.get(tag) ?? []);
}

// What the panel shows

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "bold"; text: string }
  | { kind: "cite"; tag: string; source: Source | null };

export type Block = { kind: "paragraph"; parts: Inline[] } | { kind: "list"; items: Inline[][] };

const INLINE = /\*\*(.+?)\*\*|\[([^[\]\n]+)\]/g;

/** Splits a line into text, **bold** and citations. A bracket is a citation when every
 *  tag in it names a section that was sent; the server has already removed the rest. */
export function inline(text: string, sources: Source[] = []): Inline[] {
  const byTag = new Map(sources.map((s) => [s.tag, s]));
  const parts: Inline[] = [];
  let last = 0;
  const push = (part: Inline) => {
    const prev = parts.at(-1);
    if (part.kind === "text" && prev?.kind === "text") prev.text += part.text;
    else if (part.kind !== "text" || part.text) parts.push(part);
  };
  for (const m of text.matchAll(INLINE)) {
    push({ kind: "text", text: text.slice(last, m.index) });
    if (m[1] !== undefined) {
      push({ kind: "bold", text: m[1] });
    } else {
      const tags = m[2].split(";").map((t) => t.trim());
      if (tags.every((t) => byTag.has(t))) tags.forEach((tag) => push({ kind: "cite", tag, source: byTag.get(tag)! }));
      else push({ kind: "text", text: m[0] });
    }
    last = m.index + m[0].length;
  }
  push({ kind: "text", text: text.slice(last) });
  return parts;
}

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** Paragraphs and bullet lists, from the plain text Gemini is asked to write. */
export function blocks(text: string, sources: Source[] = []): Block[] {
  const out: Block[] = [];
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    const prev = out.at(-1);
    if (BULLET.test(line)) {
      const item = inline(line.replace(BULLET, ""), sources);
      if (prev?.kind === "list") prev.items.push(item);
      else out.push({ kind: "list", items: [item] });
    } else {
      out.push({ kind: "paragraph", parts: inline(line.trim(), sources) });
    }
  }
  return out;
}
