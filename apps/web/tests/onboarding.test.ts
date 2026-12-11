/** The onboarding checklist (docs/assistant.md, batch 4d). */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchChecklist, progress, requestChecklist, saveTick, withTick, type Checklist } from "@/lib/onboarding";

const CHECKLIST: Checklist = {
  answer: "Bills and payments",
  intro: "Here is your first week in bookkeeping and accounts payable.",
  items: [
    { id: "d1", when: "day1", text: "Meet Grace Kim for HR paperwork.", cite: "ONB-03 §2" },
    { id: "d2", when: "day1", text: "Read FIN-01.", cite: "ONB-03 §3" },
    { id: "w1", when: "week1", text: "Shadow Priya Raman through one payment run.", cite: "ONB-03 §3" },
  ],
  sources: [
    {
      tag: "ONB-03 §2",
      code: "ONB-03",
      title: "ONB-03 New Hire Checklists by Role",
      section: "Section 2: Everyone, day 1",
      link: "https://docs.google.com/document/d/onb03/edit",
    },
  ],
  checked: [],
  model: "gemini-3.5-flash",
  created_at: "2026-12-11T15:00:00+00:00",
};

const reply = (checklist: Checklist | null, status = 200) =>
  Response.json({ question: "What will you be working on?", onboarding: checklist }, { status });

describe("the backend calls", () => {
  it("reads, builds and ticks through the backend proxy", async () => {
    const fetchFn = vi.fn(async () => reply(CHECKLIST));
    expect(await fetchChecklist(fetchFn)).toEqual({ ok: true, checklist: CHECKLIST });
    await requestChecklist("Bills and payments", fetchFn);
    await saveTick("d/1", true, fetchFn);
    const calls = fetchFn.mock.calls as unknown as [string, RequestInit][];
    expect(calls.map(([url, init]) => [url, init.method ?? "GET", init.body])).toEqual([
      ["/api/backend/assistant/onboarding", "GET", undefined],
      ["/api/backend/assistant/onboarding", "POST", JSON.stringify({ answer: "Bills and payments" })],
      ["/api/backend/assistant/onboarding/items/d%2F1", "PUT", JSON.stringify({ done: true })],
    ]);
  });

  it("gives the backend's message, or a plain one, when a call fails", async () => {
    const busy = async () => Response.json({ detail: "Gemini's free tier is busy." }, { status: 503 });
    expect(await requestChecklist("x", busy)).toEqual({ ok: false, error: "Gemini's free tier is busy." });
    const offline = async () => {
      throw new TypeError("fetch failed");
    };
    expect(await fetchChecklist(offline)).toEqual({
      ok: false,
      error: "Could not reach the server. Check your connection and try again.",
    });
  });
});

describe("ticks", () => {
  it("keeps ticks in list order and counts them", () => {
    const one = withTick(CHECKLIST, "w1", true);
    const two = withTick(one, "d1", true);
    expect(two.checked).toEqual(["d1", "w1"]);
    expect(withTick(two, "w1", false).checked).toEqual(["d1"]);
    expect(progress(two)).toEqual({ done: 2, total: 3 });
    expect(progress({ ...two, checked: ["d1", "gone"] })).toEqual({ done: 1, total: 3 });
  });
});

describe("the tab's copy", () => {
  beforeEach(() => vi.resetModules());

  it("loads once, builds from an answer and keeps it", async () => {
    const store = await import("@/lib/onboarding");
    const fetchFn = vi.fn(async () => reply(null));
    await store.loadOnboarding(fetchFn);
    await store.loadOnboarding(fetchFn);
    expect(fetchFn).toHaveBeenCalledTimes(1);
    expect(store.getOnboarding()).toMatchObject({ status: "ready", checklist: null });

    let finish: (r: Response) => void = () => {};
    const pending = store.answerQuestion("  Bills and payments ", () => new Promise((r) => (finish = r)));
    expect(store.getOnboarding().building).toBe("Bills and payments");
    await store.answerQuestion("Again", fetchFn); // one at a time
    expect(fetchFn).toHaveBeenCalledTimes(1);
    finish(reply(CHECKLIST));
    await pending;
    expect(store.getOnboarding()).toMatchObject({ checklist: CHECKLIST, building: null, asking: false });
  });

  it("shows the question again with the error when building fails", async () => {
    const store = await import("@/lib/onboarding");
    await store.loadOnboarding(async () => reply(CHECKLIST));
    store.askAgain(true);
    await store.answerQuestion("Managing a team", async () =>
      Response.json({ detail: "The assistant couldn't build your checklist." }, { status: 503 }),
    );
    expect(store.getOnboarding()).toMatchObject({
      checklist: CHECKLIST,
      asking: true,
      building: null,
      error: "The assistant couldn't build your checklist.",
    });
  });

  it("ticks at once and puts the tick back if the backend refuses", async () => {
    const store = await import("@/lib/onboarding");
    await store.loadOnboarding(async () => reply(CHECKLIST));
    let finish: (r: Response) => void = () => {};
    const pending = store.tickItem("d2", true, () => new Promise((r) => (finish = r)));
    expect(store.getOnboarding().checklist?.checked).toEqual(["d2"]);
    finish(reply({ ...CHECKLIST, checked: ["d2"] }));
    await pending;
    expect(store.getOnboarding().checklist?.checked).toEqual(["d2"]);

    await store.tickItem("d1", true, async () =>
      Response.json({ detail: "That checklist item no longer exists." }, { status: 404 }),
    );
    expect(store.getOnboarding().checklist?.checked).toEqual(["d2"]);
    expect(store.getOnboarding().error).toBe("That checklist item no longer exists.");
  });

  it("forgets the checklist at sign-out, even one still being built", async () => {
    const store = await import("@/lib/onboarding");
    let finish: (r: Response) => void = () => {};
    const pending = store.answerQuestion("Bills and payments", () => new Promise((r) => (finish = r)));
    store.clearOnboarding();
    finish(reply(CHECKLIST));
    await pending;
    expect(store.getOnboarding()).toEqual(store.INITIAL);
  });
});
