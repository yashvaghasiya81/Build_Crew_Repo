// Saved chat history (spec 014): API calls and the date grouping of the "Recent chats" list.
// This file is IDENTICAL in frontend/website/src and frontend/widget/src: edit both together.
// Only the owner's chats are ever returned: the API takes the user from the token.

import { ChatResponse, Citation, request } from "./api";

export type ConversationSummary = {
  id: string;
  title: string;
  pinned: boolean;
  created_at: string;
  updated_at: string;
};

export type SavedTurn = {
  question: string;
  answer: string;
  kind: ChatResponse["kind"];
  note: string | null;
  citations: Citation[];
  created_at: string | null;
};

export type ConversationDetail = ConversationSummary & { turns: SavedTurn[] };

/** The API failed (not a 401, which throws `Unauthorized`). */
export class HistoryUnavailable extends Error {}

export async function listConversations(token: string, query = ""): Promise<ConversationSummary[]> {
  const q = query.trim();
  const path = q ? `/conversations?q=${encodeURIComponent(q)}` : "/conversations";
  const res = await request("GET", path, undefined, token);
  if (!res.ok) throw new HistoryUnavailable();
  return res.json();
}

/** null when the chat does not exist (or is not the user's: the API answers the same). */
export async function getConversation(token: string, id: string): Promise<ConversationDetail | null> {
  const res = await request("GET", `/conversations/${encodeURIComponent(id)}`, undefined, token);
  if (res.status === 404) return null;
  if (!res.ok) throw new HistoryUnavailable();
  return res.json();
}

export async function updateConversation(
  token: string,
  id: string,
  change: { title?: string; pinned?: boolean },
): Promise<ConversationSummary | null> {
  const res = await request("PATCH", `/conversations/${encodeURIComponent(id)}`, change, token);
  if (res.status === 404) return null;
  if (!res.ok) throw new HistoryUnavailable();
  return res.json();
}

export async function deleteConversation(token: string, id: string): Promise<void> {
  const res = await request("DELETE", `/conversations/${encodeURIComponent(id)}`, undefined, token);
  if (!res.ok && res.status !== 404) throw new HistoryUnavailable();
}

/** A new chat id (the API's session id). crypto.randomUUID is missing on plain http by LAN IP. */
export function newChatId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; // version 4
  b[8] = (b[8] & 0x3f) | 0x80; // variant
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export type ChatGroup = { label: string; items: ConversationSummary[] };

function dayStart(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** Pinned first, then Today, Yesterday, and one group per earlier day ("March 3, 2026"). */
export function groupChats(chats: ConversationSummary[], now = new Date()): ChatGroup[] {
  const groups: ChatGroup[] = [];
  const add = (label: string, c: ConversationSummary) => {
    const last = groups[groups.length - 1];
    if (last && last.label === label) last.items.push(c);
    else groups.push({ label, items: [c] });
  };
  const pinned = chats.filter((c) => c.pinned);
  if (pinned.length) groups.push({ label: "Pinned", items: pinned });
  const today = dayStart(now);
  for (const c of chats.filter((x) => !x.pinned)) {
    const day = dayStart(new Date(c.updated_at));
    if (day >= today) add("Today", c);
    else if (day >= today - DAY_MS) add("Yesterday", c);
    else add(formatDate(c.updated_at), c);
  }
  return groups;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
}

/** The line under a chat's title: the time for today and yesterday, else the date. */
export function chatSubtitle(c: ConversationSummary, now = new Date()): string {
  const d = new Date(c.updated_at);
  if (dayStart(d) >= dayStart(now) - DAY_MS) {
    return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  }
  return formatDate(c.updated_at);
}

/** A saved turn as the chat's own response shape, so it renders like a live answer. */
export function turnResponse(t: SavedTurn): ChatResponse {
  return {
    kind: t.kind,
    answer: t.answer,
    citations: t.citations,
    route: "",
    follow_up: t.kind === "follow_up",
    note: t.note,
  };
}
