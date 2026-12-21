// Admin panel (spec 017 FR-012): Users, Groups, Documents, Widget, Usage for the admin's own
// company. Everything shown is rendered as text nodes. The server enforces who may do what;
// this page only reflects it.
import { FormEvent, useCallback, useEffect, useState } from "react";
import { Unauthorized } from "../api";
import { AdminDocument, AdminGroup, AdminRefused, AdminUser, UsageDay, Widget, adminApi } from "./adminApi";
import "./admin.css";

type Tab = "users" | "groups" | "documents" | "widget" | "usage";
const TABS: { id: Tab; label: string }[] = [
  { id: "users", label: "Users" },
  { id: "groups", label: "Groups" },
  { id: "documents", label: "Documents" },
  { id: "widget", label: "Widget" },
  { id: "usage", label: "Usage" },
];

type Props = { token: string; email: string; onBack: () => void; onUnauthorized: () => void };

export function AdminPage(props: Props) {
  const [tab, setTab] = useState<Tab>("users");
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [groups, setGroups] = useState<AdminGroup[]>([]);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const guard = useCallback(
    async (action: () => Promise<unknown>, done?: string) => {
      try {
        await action();
        if (done) setMessage({ ok: true, text: done });
        return true;
      } catch (err) {
        if (err instanceof Unauthorized) props.onUnauthorized();
        else setMessage({ ok: false, text: err instanceof AdminRefused ? err.message : "Something went wrong. Try again." });
        return false;
      }
    },
    [props],
  );

  const reload = useCallback(async () => {
    await guard(async () => {
      const [u, g] = await Promise.all([adminApi.users(props.token), adminApi.groups(props.token)]);
      setUsers(u);
      setGroups(g);
    });
  }, [guard, props.token]);

  useEffect(() => {
    reload();
  }, [reload]);

  const ctx = { token: props.token, users, groups, guard, reload };
  return (
    <div className="admin-page">
      <header className="topbar">
        <div className="brand"><span className="brand-name">Admin</span></div>
        <div className="topbar-actions">
          <span className="account-email">{props.email}</span>
          <button type="button" className="ghost-button" onClick={props.onBack}>Back to chat</button>
        </div>
      </header>
      <nav className="admin-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""}
                  onClick={() => { setTab(t.id); setMessage(null); }}>
            {t.label}
          </button>
        ))}
      </nav>
      {message && <p className={message.ok ? "admin-note ok" : "admin-note error"} role="status">{message.text}</p>}
      <main className="admin-body">
        {tab === "users" && <UsersTab {...ctx} />}
        {tab === "groups" && <GroupsTab {...ctx} />}
        {tab === "documents" && <DocumentsTab {...ctx} />}
        {tab === "widget" && <WidgetTab {...ctx} />}
        {tab === "usage" && <UsageTab {...ctx} />}
      </main>
    </div>
  );
}

type Ctx = {
  token: string;
  users: AdminUser[];
  groups: AdminGroup[];
  guard: (action: () => Promise<unknown>, done?: string) => Promise<boolean>;
  reload: () => Promise<void>;
};

function UsersTab({ token, users, groups, guard, reload }: Ctx) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"member" | "admin">("member");
  const groupName = (id: string) => groups.find((g) => g.id === id)?.name ?? "?";

  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (await guard(() => adminApi.addUser(token, email, role), `Added ${email}. They can sign in with SSO.`)) {
      setEmail("");
      reload();
    }
  };
  const change = async (u: AdminUser, c: { role?: "admin" | "member"; disabled?: boolean }) => {
    if (await guard(() => adminApi.updateUser(token, u.id, c), `Updated ${u.email}.`)) reload();
  };

  return (
    <section>
      <form className="admin-form" onSubmit={add}>
        <input type="email" required placeholder="name@company.com" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Email" />
        <select value={role} onChange={(e) => setRole(e.target.value as "member" | "admin")} aria-label="Role">
          <option value="member">Member</option>
          <option value="admin">Admin</option>
        </select>
        <button type="submit" className="primary-button">Add user</button>
      </form>
      <table className="admin-table">
        <thead><tr><th>Email</th><th>Role</th><th>Groups</th><th>Status</th><th /></tr></thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.id} className={u.disabled ? "muted" : ""}>
              <td>{u.email}</td>
              <td>
                <select value={u.role} aria-label={`Role of ${u.email}`} onChange={(e) => change(u, { role: e.target.value as "admin" | "member" })}>
                  <option value="member">Member</option>
                  <option value="admin">Admin</option>
                </select>
              </td>
              <td>{u.groups.map(groupName).join(", ") || "—"}</td>
              <td>{u.disabled ? "Disabled" : "Active"}</td>
              <td>
                <button type="button" className="ghost-button" onClick={() => change(u, { disabled: !u.disabled })}>
                  {u.disabled ? "Enable" : "Disable"}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function GroupsTab({ token, users, groups, guard, reload }: Ctx) {
  const [name, setName] = useState("");
  const [adding, setAdding] = useState<Record<string, string>>({});
  const email = (id: string) => users.find((u) => u.id === id)?.email ?? "?";

  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (await guard(() => adminApi.addGroup(token, name), `Created ${name}.`)) {
      setName("");
      reload();
    }
  };
  const member = async (g: AdminGroup, user: string, on: boolean) => {
    if (user && (await guard(() => adminApi.setMember(token, g.id, user, on), on ? "Added to group." : "Removed from group."))) reload();
  };
  const remove = async (g: AdminGroup) => {
    if (await guard(() => adminApi.deleteGroup(token, g.id), `Deleted ${g.name}.`)) reload();
  };

  return (
    <section>
      <form className="admin-form" onSubmit={add}>
        <input required maxLength={80} placeholder="Group name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Group name" />
        <button type="submit" className="primary-button">Create group</button>
      </form>
      {groups.map((g) => (
        <div key={g.id} className="admin-card">
          <div className="admin-card-head">
            <strong>{g.name}</strong>
            <button type="button" className="ghost-button danger" onClick={() => remove(g)}>Delete group</button>
          </div>
          <ul className="chips">
            {g.members.map((m) => (
              <li key={m}>{email(m)} <button type="button" aria-label={`Remove ${email(m)}`} onClick={() => member(g, m, false)}>×</button></li>
            ))}
            {g.members.length === 0 && <li className="muted">No members</li>}
          </ul>
          <div className="admin-form">
            <select value={adding[g.id] ?? ""} onChange={(e) => setAdding({ ...adding, [g.id]: e.target.value })} aria-label={`Add member to ${g.name}`}>
              <option value="">Add a member…</option>
              {users.filter((u) => !g.members.includes(u.id)).map((u) => <option key={u.id} value={u.id}>{u.email}</option>)}
            </select>
            <button type="button" className="ghost-button" onClick={() => member(g, adding[g.id] ?? "", true)}>Add</button>
          </div>
        </div>
      ))}
    </section>
  );
}

// Tick-box list: pick any number of groups or people without Ctrl+click.
function CheckList(props: { title: string; items: { id: string; label: string }[]; chosen: string[]; onChange: (ids: string[]) => void }) {
  const { title, items, chosen, onChange } = props;
  const toggle = (id: string) => onChange(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]);
  return (
    <fieldset className="check-list">
      <legend>{title}{chosen.length > 0 ? ` (${chosen.length} selected)` : ""}</legend>
      <div className="check-list-items">
        {items.map((it) => (
          <label key={it.id} className="check-item">
            <input type="checkbox" checked={chosen.includes(it.id)} onChange={() => toggle(it.id)} />
            <span>{it.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function DocumentsTab({ token, users, groups, guard }: Ctx) {
  const [docs, setDocs] = useState<AdminDocument[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [readersU, setReadersU] = useState<string[]>([]);
  const [readersG, setReadersG] = useState<string[]>([]);
  const load = useCallback(() => guard(async () => setDocs(await adminApi.documents(token))), [guard, token]);
  useEffect(() => { load(); }, [load]);
  // Spec 019 FR-008: while an upload is still pending or processing, refresh every 2 s.
  const busy = docs.some((d) => d.status === "pending" || d.status === "processing");
  useEffect(() => {
    if (!busy) return;
    const timer = window.setInterval(() => {
      adminApi.documents(token).then(setDocs).catch(() => undefined);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [busy, token]);
  const label = (d: AdminDocument) => [...d.groups.map((g) => groups.find((x) => x.id === g)?.name ?? "?"), ...d.users.map((u) => users.find((x) => x.id === u)?.email ?? "?")].join(", ");

  const upload = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    if (await guard(() => adminApi.upload(token, file, readersU, readersG), "Uploaded. Processing has started; the status updates by itself.")) {
      setFile(null);
      setReadersU([]);
      setReadersG([]);
      (e.target as HTMLFormElement).reset();
      load();
    }
  };
  const remove = async (d: AdminDocument) => {
    if (await guard(() => adminApi.deleteDocument(token, d.id), `Deleted ${d.title}.`)) load();
  };

  return (
    <section>
      <form className="admin-form wrap" onSubmit={upload}>
        <input type="file" accept=".md,.txt,.pdf,.docx" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="File" />
        <CheckList title="Groups" items={groups.map((g) => ({ id: g.id, label: g.name }))} chosen={readersG} onChange={setReadersG} />
        <CheckList title="People" items={users.map((u) => ({ id: u.id, label: u.email }))} chosen={readersU} onChange={setReadersU} />
        <button type="submit" className="primary-button">Upload</button>
        <button type="button" className="ghost-button" onClick={() => load()}>Refresh</button>
      </form>
      <table className="admin-table">
        <thead><tr><th>Title</th><th>Source</th><th>Who can read</th><th>Status</th><th /></tr></thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.title}</td>
              <td>{d.source}</td>
              <td>{label(d) || "—"}</td>
              <td>{d.status === "processing" ? "processing…" : d.status}{d.reason ? ` (${d.reason})` : ""}</td>
              <td>
                {d.source === "upload" && (
                  <button type="button" className="ghost-button danger" onClick={() => remove(d)}>Delete</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function WidgetTab({ token, guard }: Ctx) {
  const [w, setW] = useState<Widget | null>(null);
  const [origins, setOrigins] = useState("");
  useEffect(() => {
    guard(async () => {
      const got = await adminApi.widget(token);
      setW(got);
      setOrigins(got.allowed_origins.join("\n"));
    });
  }, [guard, token]);
  if (!w) return <p className="muted">Loading…</p>;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const list = origins.split(/\s+/).filter(Boolean);
    await guard(async () => {
      const got = await adminApi.saveWidget(token, { allowed_origins: list, title: w.title, color: w.color });
      setW(got);
      setOrigins(got.allowed_origins.join("\n"));
    }, "Saved. Allowed websites take effect within a minute.");
  };

  return (
    <form className="admin-stack" onSubmit={save}>
      <label>Allowed websites (one per line, e.g. https://www.your-site.com)
        <textarea rows={4} value={origins} onChange={(e) => setOrigins(e.target.value)} />
      </label>
      <label>Title <input value={w.title} maxLength={60} onChange={(e) => setW({ ...w, title: e.target.value })} /></label>
      <label>Colour <input type="color" value={w.color} onChange={(e) => setW({ ...w, color: e.target.value })} /></label>
      <button type="submit" className="primary-button">Save</button>
      <label>Embed code: paste it before &lt;/body&gt; on an allowed website
        <textarea readOnly rows={3} value={w.snippet} onFocus={(e) => e.target.select()} />
      </label>
    </form>
  );
}

function UsageTab({ token, guard }: Ctx) {
  const [days, setDays] = useState<UsageDay[]>([]);
  useEffect(() => { guard(async () => setDays(await adminApi.usage(token))); }, [guard, token]);
  const total = days.reduce((n, d) => n + d.questions, 0);
  const max = Math.max(1, ...days.map((d) => d.questions));
  return (
    <section>
      <p><strong>{total}</strong> questions in the last 30 days.</p>
      <table className="admin-table">
        <thead><tr><th>Day</th><th>Questions</th><th /><th>Answered</th><th>No answer</th><th>Refused</th></tr></thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.day}>
              <td>{d.day}</td>
              <td>{d.questions}</td>
              <td><span className="bar" style={{ width: `${(d.questions / max) * 120}px` }} /></td>
              <td>{d.answered}</td>
              <td>{d.no_answer}</td>
              <td>{d.refused}</td>
            </tr>
          ))}
          {days.length === 0 && <tr><td colSpan={6} className="muted">No questions yet.</td></tr>}
        </tbody>
      </table>
    </section>
  );
}
