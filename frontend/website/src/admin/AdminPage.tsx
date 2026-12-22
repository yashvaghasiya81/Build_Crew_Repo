// Admin panel (spec 017 FR-012): Users, Groups, Documents, Widget, Usage for the admin's own
// company. Everything shown is rendered as text nodes. The server enforces who may do what;
// this page only reflects it.
import { FormEvent, ReactNode, useCallback, useEffect, useState } from "react";
import { Unauthorized } from "../api";
import { FolioPages, DocIcon, GroupsIcon, LogoMark, SearchIcon, SendIcon, UploadIcon, UsageIcon, UsersIcon, WidgetIcon } from "../icons";
import { AdminDocument, AdminGroup, AdminRefused, AdminUser, UsageDay, Widget, adminApi } from "./adminApi";
import "./admin.css";

type Tab = "users" | "groups" | "documents" | "widget" | "usage";
const TABS: { id: Tab; label: string; about: string; icon: ReactNode }[] = [
  { id: "users", label: "Users", about: "Add people and choose who can manage the assistant.", icon: <UsersIcon /> },
  { id: "groups", label: "Groups", about: "Groups decide who can read which documents.", icon: <GroupsIcon /> },
  { id: "documents", label: "Documents", about: "Upload files and choose who can read them.", icon: <DocIcon /> },
  { id: "widget", label: "Widget", about: "Put the assistant on your own website.", icon: <WidgetIcon /> },
  { id: "usage", label: "Usage", about: "How many questions people asked, and how often they got an answer.", icon: <UsageIcon /> },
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
  const shown = TABS.find((t) => t.id === tab)!;
  return (
    <div className="admin-page">
      <header className="admin-rail">
        <div className="brand"><LogoMark size={30} /><span className="brand-name">Admin</span></div>
        <nav className="admin-tabs" role="tablist" aria-label="Admin sections">
          {TABS.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""}
                    onClick={() => { setTab(t.id); setMessage(null); }}>
              {t.icon} {t.label}
            </button>
          ))}
        </nav>
        <div className="admin-rail-foot">
          <span className="account-email" title={props.email}>{props.email}</span>
          <button type="button" className="ghost-button" onClick={props.onBack}>Back to chat</button>
        </div>
      </header>
      <main className="admin-body">
        <div className="admin-heading">
          <div>
            <h1>{shown.label}</h1>
            <p>{shown.about}</p>
          </div>
          <FolioPages size={72} />
        </div>
        {message && <p className={message.ok ? "admin-note ok" : "admin-note error"} role="status">{message.text}</p>}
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

/** A row of plain figures above a table. */
function Stats({ items }: { items: [string, number | string][] }) {
  return (
    <dl className="admin-stats">
      {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

const Chips = ({ names }: { names: string[] }) =>
  names.length === 0 ? <>—</> : <ul className="chips">{names.map((n, i) => <li key={i}>{n}</li>)}</ul>;

function UsersTab({ token, users, groups, guard, reload }: Ctx) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"member" | "admin">("member");
  const [query, setQuery] = useState("");
  const wanted = query.trim().toLowerCase();
  const found = users.filter((u) => u.email.toLowerCase().includes(wanted));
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
      <Stats items={[["People", users.length], ["Admins", users.filter((u) => u.role === "admin").length],
                     ["Disabled", users.filter((u) => u.disabled).length]]} />
      <form className="admin-form" onSubmit={add}>
        <input type="email" required placeholder="name@company.com" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Email" />
        <select value={role} onChange={(e) => setRole(e.target.value as "member" | "admin")} aria-label="Role">
          <option value="member">Member</option>
          <option value="admin">Admin</option>
        </select>
        <button type="submit" className="primary-button">Add user</button>
        <label className="admin-search">
          <SearchIcon />
          <input type="search" placeholder="Search people" aria-label="Search people" value={query}
                 onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); /* not "Add user" */ }}
                 onChange={(e) => setQuery(e.target.value)} />
        </label>
      </form>
      <div className="admin-table-wrap"><table className="admin-table">
        <thead><tr><th>Email</th><th>Role</th><th>Groups</th><th>Status</th><th /></tr></thead>
        <tbody>
          {found.map((u) => (
            <tr key={u.id} className={u.disabled ? "muted" : ""}>
              <td><span className="person"><span className="avatar" aria-hidden="true">{u.email.charAt(0).toUpperCase()}</span>{u.email}</span></td>
              <td>
                <select value={u.role} aria-label={`Role of ${u.email}`} onChange={(e) => change(u, { role: e.target.value as "admin" | "member" })}>
                  <option value="member">Member</option>
                  <option value="admin">Admin</option>
                </select>
              </td>
              <td><Chips names={u.groups.map(groupName)} /></td>
              <td><span className={u.disabled ? "status" : "status status-good"}>{u.disabled ? "Disabled" : "Active"}</span></td>
              <td>
                <button type="button" className="ghost-button" onClick={() => change(u, { disabled: !u.disabled })}>
                  {u.disabled ? "Enable" : "Disable"}
                </button>
              </td>
            </tr>
          ))}
          {wanted && found.length === 0 && <tr><td colSpan={5} className="muted">Nobody matches "{query.trim()}".</td></tr>}
        </tbody>
      </table></div>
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
      <div className="admin-cards">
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
      </div>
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

const STATUS: Record<AdminDocument["status"], { text: string; look: string }> = {
  ingested: { text: "Ready", look: "status-good" },
  pending: { text: "Waiting", look: "status-wait" },
  processing: { text: "Processing…", look: "status-wait" },
  failed: { text: "Failed", look: "status-bad" },
};

function DocumentsTab({ token, users, groups, guard }: Ctx) {
  const [docs, setDocs] = useState<AdminDocument[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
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
  const readers = (d: AdminDocument) => [...d.groups.map((g) => groups.find((x) => x.id === g)?.name ?? "?"), ...d.users.map((u) => users.find((x) => x.id === u)?.email ?? "?")];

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
      <form className="admin-upload" onSubmit={upload}>
        <div className={over ? "drop-zone over" : "drop-zone"} onDragEnter={() => setOver(true)}
             onDragLeave={() => setOver(false)} onDrop={() => setOver(false)}>
          <UploadIcon />
          <strong>{file ? file.name : "Drop a file here, or click to choose one"}</strong>
          <small>PDF, Word, text, Markdown or an image (PNG, JPG)</small>
          <input type="file" accept=".md,.txt,.pdf,.docx,.png,.jpg,.jpeg" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="File" />
        </div>
        <div className="admin-readers">
        <CheckList title="Groups" items={groups.map((g) => ({ id: g.id, label: g.name }))} chosen={readersG} onChange={setReadersG} />
        <CheckList title="People" items={users.map((u) => ({ id: u.id, label: u.email }))} chosen={readersU} onChange={setReadersU} />
        </div>
        <div className="admin-actions">
          <button type="submit" className="primary-button">Upload</button>
          <button type="button" className="ghost-button" onClick={() => load()}>Refresh</button>
        </div>
      </form>
      <div className="admin-table-wrap"><table className="admin-table">
        <thead><tr><th>Title</th><th>Source</th><th>Who can read</th><th>Status</th><th /></tr></thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}>
              <td>{d.title}</td>
              <td>{d.source}</td>
              <td><Chips names={readers(d)} /></td>
              <td><span className={`status ${STATUS[d.status].look}`}>{STATUS[d.status].text}{d.reason ? ` (${d.reason})` : ""}</span></td>
              <td>
                {d.source === "upload" && (
                  <button type="button" className="ghost-button danger" onClick={() => remove(d)}>Delete</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </section>
  );
}

const THEME_COLOR = "#1f55c4"; // --c-primary in tokens.css (light)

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
    <div className="admin-widget">
    <form className="admin-stack" onSubmit={save}>
      <label>Allowed websites (one per line, e.g. https://www.your-site.com)
        <textarea rows={4} value={origins} onChange={(e) => setOrigins(e.target.value)} />
      </label>
      <label>Title <input value={w.title} maxLength={60} onChange={(e) => setW({ ...w, title: e.target.value })} /></label>
      <div className="color-field">
        <label htmlFor="widget-color">Colour</label>
        <div>
          <input id="widget-color" type="color" value={w.color} onChange={(e) => setW({ ...w, color: e.target.value })} />
          <span>{w.color}</span>
          {w.color.toLowerCase() !== THEME_COLOR && (
            <button type="button" className="text-button" onClick={() => setW({ ...w, color: THEME_COLOR })}>Use theme blue</button>
          )}
        </div>
      </div>
      <button type="submit" className="primary-button">Save</button>
      <label>Embed code: paste it before &lt;/body&gt; on an allowed website
        <textarea readOnly rows={3} value={w.snippet} onFocus={(e) => e.target.select()} />
      </label>
    </form>
    <figure className="widget-preview">
      <figcaption>How it looks on your website</figcaption>
      <div className="widget-preview-page" aria-hidden="true">
        <div className="widget-preview-panel">
          <header>
            <PreviewLogo tenant={w.tenant} title={w.title} color={w.color} />
            <span><b>{w.title || "Chat"}</b><small>you@company.com</small></span>
          </header>
          <div>
            <FolioPages size={56} />
            <strong>Hi there, how can I help?</strong>
            <span className="widget-preview-chip">What is our leave policy?</span>
            <span className="widget-preview-chip">What documents can I see?</span>
          </div>
          <footer><span>Ask a question…</span><i style={{ background: w.color }}><SendIcon /></i></footer>
        </div>
        <span className="widget-preview-button" style={{ background: w.color }}><WidgetIcon /></span>
      </div>
    </figure>
    </div>
  );
}

/** The company's logo as the chat shows it, or its first letter when it has none. */
function PreviewLogo({ tenant, title, color }: { tenant: string; title: string; color: string }) {
  const [missing, setMissing] = useState(false);
  if (missing) return <i className="widget-preview-letter" style={{ background: color }}>{title.trim().charAt(0).toUpperCase() || "C"}</i>;
  return <img src={`/embed/logos/${encodeURIComponent(tenant)}.svg`} alt="" width={26} height={26} onError={() => setMissing(true)} />;
}

function UsageTab({ token, guard }: Ctx) {
  const [days, setDays] = useState<UsageDay[]>([]);
  useEffect(() => { guard(async () => setDays(await adminApi.usage(token))); }, [guard, token]);
  const total = days.reduce((n, d) => n + d.questions, 0);
  const answered = days.reduce((n, d) => n + d.answered, 0);
  const max = Math.max(1, ...days.map((d) => d.questions));
  return (
    <section>
      <Stats items={[["Questions in the last 30 days", total], ["Answered", answered],
                     ["Answer rate", total ? `${Math.round((answered / total) * 100)}%` : "—"]]} />
      <p className="usage-key" aria-hidden="true"><span><i /> Answered</span><span><i className="other" /> No answer or refused</span></p>
      <div className="admin-table-wrap"><table className="admin-table">
        <thead><tr><th>Day</th><th>Questions</th><th /><th>Answered</th><th>No answer</th><th>Refused</th></tr></thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.day}>
              <td>{d.day}</td>
              <td>{d.questions}</td>
              <td>
                <span className="usage-bar" aria-hidden="true">
                  {d.answered > 0 && <i style={{ width: `${(d.answered / max) * 100}%` }} />}
                  {d.questions > d.answered && <i className="other" style={{ width: `${((d.questions - d.answered) / max) * 100}%` }} />}
                </span>
              </td>
              <td>{d.answered}</td>
              <td>{d.no_answer}</td>
              <td>{d.refused}</td>
            </tr>
          ))}
          {days.length === 0 && <tr><td colSpan={6} className="muted">No questions yet.</td></tr>}
        </tbody>
      </table></div>
    </section>
  );
}
