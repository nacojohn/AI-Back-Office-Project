/** The SOP assistant's chat (docs/assistant.md, batch 4c). */
import { describe, expect, it, vi } from "vitest";

import {
  applyEvent,
  ask,
  blocks,
  citedSources,
  historyOf,
  inline,
  type AskEvent,
  type Message,
  type Source,
} from "@/lib/assistant";
import { answersLabel, embedLabel, setAnswerModel } from "@/lib/sop";

const FIN_01: Source = {
  tag: "FIN-01 §2",
  code: "FIN-01",
  title: "FIN-01 Expense and Payment Approval Policy",
  section: "Section 2: Approval limits",
  link: "https://docs.google.com/document/d/fin01/edit",
};
const ONB_02: Source = { ...FIN_01, tag: "ONB-02 §5", code: "ONB-02", link: null };

/** A streamed answer, cut into chunks that split lines and characters. */
function streamed(events: unknown[], chunk = 7): Response {
  const body = events.map((e) => JSON.stringify(e) + "\n").join("");
  const bytes = new TextEncoder().encode(body);
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += chunk) controller.enqueue(bytes.slice(i, i + chunk));
      controller.close();
    },
  });
  return new Response(stream, { headers: { "content-type": "application/x-ndjson" } });
}

async function collect(fetchFn: typeof fetch): Promise<AskEvent[]> {
  const events: AskEvent[] = [];
  await ask("Who approves $3,200?", [{ role: "user", text: "Hi" }], (e) => events.push(e), fetchFn);
  return events;
}

const ANSWER: AskEvent[] = [
  { type: "sources", sources: [FIN_01, ONB_02] },
  { type: "text", text: "The Controller [FIN-01 §2]. " },
  { type: "text", text: "Ünïcode ok." },
  { type: "end", refused: false, cited: ["FIN-01 §2"], removed: 0, model: "gemini-3.5-flash" },
];

describe("ask", () => {
  it("posts the question and history, and reads the streamed events", async () => {
    const fetchFn = vi.fn<typeof fetch>(async () => streamed(ANSWER));
    expect(await collect(fetchFn)).toEqual(ANSWER);
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toBe("/api/backend/assistant/ask");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      question: "Who approves $3,200?",
      history: [{ role: "user", text: "Hi" }],
    });
  });

  it("turns failures into an error event", async () => {
    const noIndex = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "The SOPs haven't been indexed yet." }, { status: 409 }),
    );
    expect(await collect(noIndex)).toEqual([{ type: "error", message: "The SOPs haven't been indexed yet." }]);
    const signedOut = vi.fn<typeof fetch>(async () => new Response("", { status: 401 }));
    expect(await collect(signedOut)).toEqual([{ type: "error", message: "Your session ended. Sign in again." }]);
    const offline = vi.fn<typeof fetch>(async () => {
      throw new TypeError("fetch failed");
    });
    expect((await collect(offline))[0]).toMatchObject({ type: "error", message: expect.stringMatching(/reach/) });
    const cut = vi.fn<typeof fetch>(async () => streamed(ANSWER.slice(0, 2)));
    expect((await collect(cut)).at(-1)).toEqual({ type: "error", message: "The answer was cut off. Try again." });
  });
});

describe("the conversation", () => {
  it("builds the answer from its events and lists the sections it cites", () => {
    const answer = ANSWER.reduce(applyEvent, { role: "assistant", text: "", pending: true } as Message);
    expect(answer).toMatchObject({
      text: "The Controller [FIN-01 §2]. Ünïcode ok.",
      pending: false,
      refused: false,
      cited: ["FIN-01 §2"],
    });
    expect(citedSources(answer)).toEqual([FIN_01]);
    const failed = applyEvent(answer, { type: "error", message: "Busy" });
    expect(failed.error).toBe("Busy");
  });

  it("sends only finished turns, the last six", () => {
    const messages: Message[] = [
      ...Array.from({ length: 8 }, (_, i): Message => ({ role: i % 2 ? "assistant" : "user", text: `m${i}` })),
      { role: "assistant", text: "", error: "Busy" },
      { role: "assistant", text: "half", pending: true },
    ];
    expect(historyOf(messages).map((t) => t.text)).toEqual(["m2", "m3", "m4", "m5", "m6", "m7"]);
  });
});

describe("what the panel shows", () => {
  it("links citations to their sections and keeps other brackets as text", () => {
    expect(inline("Ask **Adaeze** [FIN-01 §2; ONB-02 §5]. Fill in [Full Name].", [FIN_01, ONB_02])).toEqual([
      { kind: "text", text: "Ask " },
      { kind: "bold", text: "Adaeze" },
      { kind: "text", text: " " },
      { kind: "cite", tag: "FIN-01 §2", source: FIN_01 },
      { kind: "cite", tag: "ONB-02 §5", source: ONB_02 },
      { kind: "text", text: ". Fill in [Full Name]." },
    ]);
  });

  it("splits paragraphs and bullet lists", () => {
    const text = "Steps:\n\n- Tell the Controller [FIN-01 §2].\n* Ask for a refund.\n\nThen wait.";
    expect(blocks(text, [FIN_01]).map((b) => (b.kind === "list" ? b.items.length : b.parts[0]))).toEqual([
      { kind: "text", text: "Steps:" },
      2,
      { kind: "text", text: "Then wait." },
    ]);
  });
});

describe("the Admin models panel", () => {
  it("shows today's counts per model", () => {
    const usage = { gemini: { embed: 1112, generate: 1 }, anthropic: { generate: 3 } };
    expect(embedLabel(usage)).toBe("1,112 of 1,000 texts embedded today");
    expect(answersLabel(usage, "gemini")).toBe("1 answer today");
    expect(answersLabel(usage, "claude")).toBe("3 answers today");
    expect(answersLabel(undefined, "claude")).toBe("0 answers today");
  });

  it("saves the answer model, or says why it can't", async () => {
    const ok = vi.fn<typeof fetch>(async () => Response.json({ chosen: "claude" }));
    expect(await setAnswerModel("claude", ok)).toEqual({ ok: true });
    const [url, init] = ok.mock.calls[0];
    expect([url, init?.method, init?.body]).toEqual([
      "/api/backend/assistant/answer-model",
      "PUT",
      JSON.stringify({ name: "claude" }),
    ]);
    const noKey = vi.fn<typeof fetch>(async () =>
      Response.json({ detail: "Claude Haiku can't be chosen: ANTHROPIC_API_KEY is not set on the server." }, { status: 409 }),
    );
    expect(await setAnswerModel("claude", noKey)).toMatchObject({ ok: false, error: expect.stringMatching(/ANTHROPIC_API_KEY/) });
    const staff = vi.fn<typeof fetch>(async () => new Response("", { status: 403 }));
    expect(await setAnswerModel("gemini", staff)).toEqual({ ok: false, error: "Only an Admin can change the answer model." });
  });
});

describe("the conversation in this tab", () => {
  it("keeps the chat in sessionStorage and drops an answer still streaming at sign-out", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("sessionStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
    const { clearChat, getChat, startAnswer } = await import("@/lib/chat-store");
    const feed = startAnswer("Who approves $3,200?");
    ANSWER.forEach(feed);
    expect(getChat().map((m) => [m.role, m.text, m.pending ?? false])).toEqual([
      ["user", "Who approves $3,200?", false],
      ["assistant", "The Controller [FIN-01 §2]. Ünïcode ok.", false],
    ]);
    expect(JSON.parse(store.get("bo-assistant-chat")!)).toHaveLength(2);

    const late = startAnswer("And over $5,000?");
    clearChat();
    late({ type: "text", text: "Two approvals." });
    expect(getChat()).toEqual([]);
    expect(store.has("bo-assistant-chat")).toBe(false);
    vi.unstubAllGlobals();
  });
});
