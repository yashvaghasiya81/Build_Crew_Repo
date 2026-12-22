// Admin panel calls (spec 017). The server decides who is an admin; the page only hides itself.
import { API_URL, Unauthorized, request } from "../api";

export type AdminUser = { id: string; email: string; role: "admin" | "member"; disabled: boolean; groups: string[] };
export type AdminGroup = { id: string; name: string; members: string[] };
export type AdminDocument = {
  id: string; kind: "document" | "upload"; title: string; source: string;
  status: "ingested" | "pending" | "processing" | "failed"; users: string[]; groups: string[];
  reason: string | null; updated_at: string | null;
};
export type Widget = { tenant: string; widget_key: string; allowed_origins: string[]; title: string; color: string; snippet: string };
export type DashboardDay = {
  day: string; questions: number; people: number; answered: number; no_answer: number; refused: number; failed: number;
  typical_ms: number | null;
};
export type Dashboard = {
  questions: number; people: number; answered: number; no_answer: number; refused: number; failed: number; cached: number;
  documents: number; records: number; both: number;
  average_ms: number | null; typical_ms: number | null; slow_ms: number | null; days: DashboardDay[];
};

export class AdminRefused extends Error {}

async function call<T>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", path: string, token: string, body?: unknown): Promise<T> {
  const res = await request(method, path, body, token);
  return handle<T>(res);
}

async function handle<T>(res: Response): Promise<T> {
  if (res.status === 401) throw new Unauthorized();
  if (!res.ok) {
    let detail = "Something went wrong. Try again.";
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") detail = data.detail;
    } catch {
      // keep the generic message
    }
    throw new AdminRefused(detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const adminApi = {
  users: (t: string) => call<AdminUser[]>("GET", "/admin/users", t),
  addUser: (t: string, email: string, role: "admin" | "member") => call<AdminUser>("POST", "/admin/users", t, { email, role }),
  updateUser: (t: string, id: string, change: { role?: "admin" | "member"; disabled?: boolean }) =>
    call<AdminUser>("PATCH", `/admin/users/${id}`, t, change),
  groups: (t: string) => call<AdminGroup[]>("GET", "/admin/groups", t),
  addGroup: (t: string, name: string) => call<AdminGroup>("POST", "/admin/groups", t, { name }),
  deleteGroup: (t: string, id: string) => call<void>("DELETE", `/admin/groups/${id}`, t),
  setMember: (t: string, group: string, user: string, member: boolean) =>
    call<void>(member ? "PUT" : "DELETE", `/admin/groups/${group}/members/${user}`, t),
  documents: (t: string) => call<AdminDocument[]>("GET", "/admin/documents", t),
  deleteDocument: (t: string, id: string) => call<void>("DELETE", `/admin/documents/${id}`, t),
  upload: async (t: string, file: File, users: string[], groups: string[]) => {
    const form = new FormData();
    form.append("file", file);
    users.forEach((u) => form.append("users", u));
    groups.forEach((g) => form.append("groups", g));
    const res = await fetch(`${API_URL}/admin/documents`, { method: "POST", headers: { Authorization: `Bearer ${t}` }, body: form });
    return handle<{ id: string; status: string }>(res);
  },
  widget: (t: string) => call<Widget>("GET", "/admin/widget", t),
  saveWidget: (t: string, w: { allowed_origins: string[]; title: string; color: string }) => call<Widget>("PUT", "/admin/widget", t, w),
  dashboard: (t: string, days: number) => call<Dashboard>("GET", `/admin/dashboard?days=${days}`, t),
};
