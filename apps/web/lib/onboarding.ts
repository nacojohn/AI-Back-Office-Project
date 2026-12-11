/** The onboarding checklist (docs/assistant.md, batch 4d): the answer to "What will you be
 *  working on?", the day-1 and week-1 items built from the SOPs, and which are ticked. Saved
 *  per person by the backend; this module keeps one copy per browser tab so the panel shows
 *  it on every page, and a checklist still being built survives moving between pages. */

import { errorOf, type Source } from "@/lib/assistant";

export type ChecklistItem = { id: string; when: "day1" | "week1"; text: string; cite: string };

export type Checklist = {
  answer: string;
  intro: string;
  items: ChecklistItem[];
  sources: Source[];
  checked: string[];
  model: string | null;
  created_at: string | null;
};

type Reply = { question: string; onboarding: Checklist | null };
type Result = { ok: true; checklist: Checklist | null } | { ok: false; error: string };

/** Quick answers, one for each role checklist in ONB-03. Anything else can be typed. */
export const ROLE_CHOICES = ["Bills and payments", "Managing a team", "Warehouse and delivery"];
export const QUESTION = "What will you be working on?";
export const ANSWER_MAX = 300;
const OFFLINE = "Could not reach the server. Check your connection and try again.";
const URL = "/api/backend/assistant/onboarding";

async function call(input: string, init: RequestInit, fetchFn: typeof fetch): Promise<Result> {
  let res: Response;
  try {
    res = await fetchFn(input, { cache: "no-store", ...init });
  } catch {
    return { ok: false, error: OFFLINE };
  }
  if (!res.ok) return { ok: false, error: await errorOf(res) };
  return { ok: true, checklist: ((await res.json()) as Reply).onboarding };
}

export function fetchChecklist(fetchFn: typeof fetch = fetch): Promise<Result> {
  return call(URL, {}, fetchFn);
}

export function requestChecklist(answer: string, fetchFn: typeof fetch = fetch): Promise<Result> {
  return call(
    URL,
    { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ answer }) },
    fetchFn,
  );
}

export function saveTick(id: string, done: boolean, fetchFn: typeof fetch = fetch): Promise<Result> {
  return call(
    `${URL}/items/${encodeURIComponent(id)}`,
    { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ done }) },
    fetchFn,
  );
}

/** The checklist with one item ticked or unticked, in list order (as the backend keeps it). */
export function withTick(checklist: Checklist, id: string, done: boolean): Checklist {
  const checked = new Set(checklist.checked);
  if (done) checked.add(id);
  else checked.delete(id);
  return { ...checklist, checked: checklist.items.map((i) => i.id).filter((i) => checked.has(i)) };
}

export function progress(checklist: Checklist): { done: number; total: number } {
  const ids = new Set(checklist.items.map((i) => i.id));
  return { done: checklist.checked.filter((id) => ids.has(id)).length, total: checklist.items.length };
}

// The tab's copy

export type OnboardingState = {
  status: "unloaded" | "loading" | "ready" | "failed"; // reading the saved checklist
  checklist: Checklist | null;
  building: string | null; // the answer a checklist is being built from
  asking: boolean; // asked for a new checklist: the question shows again
  error: string | null;
};

export const INITIAL: OnboardingState = {
  status: "unloaded",
  checklist: null,
  building: null,
  asking: false,
  error: null,
};

let state: OnboardingState = INITIAL;
let generation = 0; // bumped by clearOnboarding, so a reply for the last person is dropped
const listeners = new Set<() => void>();

function set(next: Partial<OnboardingState>) {
  state = { ...state, ...next };
  listeners.forEach((listener) => listener());
}

export function getOnboarding(): OnboardingState {
  return state;
}

export function subscribeOnboarding(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Reads the saved checklist once per tab (again after a failure). */
export async function loadOnboarding(fetchFn: typeof fetch = fetch): Promise<void> {
  if (state.status === "loading" || state.status === "ready") return;
  const mine = generation;
  set({ status: "loading", error: null });
  const result = await fetchChecklist(fetchFn);
  if (mine !== generation) return;
  if (result.ok) set({ status: "ready", checklist: result.checklist });
  else set({ status: "failed", error: result.error });
}

/** Builds a checklist from the person's answer; it replaces any earlier one. */
export async function answerQuestion(answer: string, fetchFn: typeof fetch = fetch): Promise<void> {
  const text = answer.trim();
  if (!text || state.building) return;
  const mine = generation;
  set({ building: text, error: null });
  const result = await requestChecklist(text, fetchFn);
  if (mine !== generation) return;
  if (result.ok) set({ status: "ready", checklist: result.checklist, building: null, asking: false });
  else set({ building: null, error: result.error });
}

/** Ticks or unticks an item at once, and puts it back if the backend refuses. */
export async function tickItem(id: string, done: boolean, fetchFn: typeof fetch = fetch): Promise<void> {
  if (!state.checklist) return;
  const mine = generation;
  set({ checklist: withTick(state.checklist, id, done), error: null });
  const result = await saveTick(id, done, fetchFn);
  if (mine !== generation || !state.checklist || result.ok) return; // already shown
  set({ checklist: withTick(state.checklist, id, !done), error: result.error });
}

export function askAgain(asking: boolean): void {
  set({ asking, error: null });
}

/** At sign-out: the next person to sign in on this tab starts fresh. */
export function clearOnboarding(): void {
  generation += 1;
  set(INITIAL);
}
