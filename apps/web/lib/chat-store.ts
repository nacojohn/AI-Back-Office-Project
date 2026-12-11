/** The assistant's conversation in this browser tab (sessionStorage), so it follows the
 *  person from page to page and an answer keeps streaming after they move on. Cleared at
 *  sign-out, so the next person to sign in on the tab starts fresh. Browser only. */

import { applyEvent, type AskEvent, type Message } from "@/lib/assistant";

const STORAGE_KEY = "bo-assistant-chat";
export const NO_MESSAGES: Message[] = [];

let chat: Message[] | null = null; // read from sessionStorage on first use
let conversation = 0; // bumped by clearChat, so an answer still streaming is dropped
const listeners = new Set<() => void>();

export function getChat(): Message[] {
  if (chat === null) {
    try {
      const restored = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "[]") as Message[];
      // An answer left half-written by a reload is dropped with its question.
      while (restored.at(-1)?.pending || restored.at(-1)?.role === "user") restored.pop();
      chat = restored;
    } catch {
      chat = NO_MESSAGES; // storage off or unreadable: start a new conversation
    }
  }
  return chat;
}

function save(next: Message[]) {
  chat = next;
  try {
    if (next.length) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Not kept across a reload; the chat still works.
  }
  listeners.forEach((listener) => listener());
}

export function subscribeChat(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Adds the question and an answer waiting to be written; returns what feeds that answer. */
export function startAnswer(question: string): (event: AskEvent) => void {
  const mine = conversation;
  save([...getChat(), { role: "user", text: question }, { role: "assistant", text: "", pending: true }]);
  return (event) => {
    const messages = getChat();
    const last = messages.at(-1);
    if (mine !== conversation || !last || last.role !== "assistant") return;
    save([...messages.slice(0, -1), applyEvent(last, event)]);
  };
}

export function clearChat(): void {
  conversation += 1;
  save(NO_MESSAGES);
}
