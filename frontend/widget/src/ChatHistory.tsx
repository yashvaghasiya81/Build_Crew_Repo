// "Recent chats" list (spec 014): search, pinned chats, then chats grouped by day; each chat has
// a menu to pin, rename or delete it. Titles are rendered as React text nodes, never as HTML.
// This file is IDENTICAL in frontend/website/src and frontend/widget/src: edit both together.
// Styles: history.css (also identical in both).

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { Unauthorized } from "./api";
import {
  ConversationSummary,
  chatSubtitle,
  deleteConversation,
  groupChats,
  listConversations,
  updateConversation,
} from "./history";

const icon = {
  width: 16,
  height: 16,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

const SearchIcon = () => (
  <svg {...icon}><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
);
const StarIcon = ({ filled = false }: { filled?: boolean }) => (
  <svg {...icon} width={14} height={14} fill={filled ? "currentColor" : "none"}>
    <path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.2l1-6.2L3 9.6l6.2-.9z" />
  </svg>
);
const MoreIcon = () => (
  <svg {...icon} width={18} height={18} fill="currentColor" stroke="none">
    <circle cx="5" cy="12" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="19" cy="12" r="1.8" />
  </svg>
);
const PlusIcon = () => <svg {...icon}><path d="M12 5v14M5 12h14" /></svg>;
const EditIcon = () => <svg {...icon}><path d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4" /></svg>;
const TrashIcon = () => (
  <svg {...icon}><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>
);
export const PanelIcon = () => (
  <svg {...icon} width={18} height={18}>
    <rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" />
  </svg>
);
export const HistoryIcon = () => (
  <svg {...icon} width={18} height={18}>
    <path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5M12 7v5l3 2" />
  </svg>
);

export function ChatHistory(props: {
  token: string;
  /** The chat shown now, highlighted in the list. */
  activeId: string;
  /** Bump to reload the list (after an answer is saved). */
  refreshKey: number;
  onOpen: (id: string) => void;
  onNew: () => void;
  /** The chat was deleted; if it is the open one, the caller starts a new chat. */
  onDeleted: (id: string) => void;
  onUnauthorized: () => void;
  /** Shown as a button in the heading (hide the sidebar, or go back to the chat). */
  onClose?: () => void;
  closeLabel?: string;
}) {
  const [query, setQuery] = useState("");
  const [chats, setChats] = useState<ConversationSummary[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const { token } = props;
  // Kept in a ref so a parent re-render (a new function) does not reload the list.
  const unauthorized = useRef(props.onUnauthorized);
  unauthorized.current = props.onUnauthorized;
  const onUnauthorized = () => unauthorized.current();

  // Load (and, while typing a search, debounce) the list.
  useEffect(() => {
    let live = true;
    const timer = setTimeout(async () => {
      try {
        const list = await listConversations(token, query);
        if (!live) return;
        setChats(list);
        setLoadFailed(false);
      } catch (err) {
        if (!live) return;
        if (err instanceof Unauthorized) onUnauthorized();
        else setLoadFailed(true);
      }
    }, query.trim() ? 250 : 0);
    return () => {
      live = false;
      clearTimeout(timer);
    };
    // onUnauthorized is read from a ref, so it is not a dependency.
  }, [token, query, props.refreshKey, reload]);

  /** Runs one change, then reloads; a failure shows one line above the list. */
  const act = async (work: () => Promise<unknown>) => {
    setActionError(null);
    try {
      await work();
    } catch (err) {
      if (err instanceof Unauthorized) {
        onUnauthorized();
        return;
      }
      setActionError("That didn't work. Try again in a moment.");
    }
    setReload((n) => n + 1);
  };

  const togglePin = (c: ConversationSummary) =>
    act(() => updateConversation(token, c.id, { pinned: !c.pinned }));

  const rename = (c: ConversationSummary, title: string) => {
    setRenaming(null);
    const clean = title.replace(/\s+/g, " ").trim();
    if (!clean || clean === c.title) return;
    void act(() => updateConversation(token, c.id, { title: clean.slice(0, 80) }));
  };

  const remove = (c: ConversationSummary) => {
    setDeleting(null);
    void act(async () => {
      await deleteConversation(token, c.id);
      props.onDeleted(c.id);
    });
  };

  const searching = query.trim() !== "";
  const groups = chats ? groupChats(chats) : [];

  return (
    <nav className="ch" aria-label="Chat history">
      <div className="ch-head">
        <h2>Recent chats</h2>
        {chats && !searching && <span className="ch-count">{chats.length}</span>}
        {props.onClose && (
          <button type="button" className="ch-icon-btn" aria-label={props.closeLabel ?? "Close"}
                  title={props.closeLabel ?? "Close"} onClick={props.onClose}>
            <PanelIcon />
          </button>
        )}
      </div>

      <button type="button" className="ch-new" onClick={props.onNew}>
        <PlusIcon /> <span>New chat</span>
      </button>

      <label className="ch-search">
        <SearchIcon />
        <span className="ch-visually-hidden">Search in chats</span>
        <input type="search" value={query} placeholder="Search in chats…" maxLength={100}
               onChange={(e) => setQuery(e.target.value)} />
      </label>

      {actionError && <p className="ch-alert" role="alert">{actionError}</p>}

      <div className="ch-scroll">
        {loadFailed && !chats && (
          <div className="ch-empty" role="alert">
            <p>Couldn't load your chats.</p>
            <button type="button" className="ch-link" onClick={() => setReload((n) => n + 1)}>
              Try again
            </button>
          </div>
        )}
        {!chats && !loadFailed && <p className="ch-empty" role="status">Loading chats…</p>}
        {chats && chats.length === 0 && (
          <p className="ch-empty">{searching ? "No chats match your search." : "No chats yet. Ask a question to start one."}</p>
        )}
        {groups.map((g) => (
          <section key={g.label} className="ch-group">
            <h3>{g.label}</h3>
            <ul>
              {g.items.map((c) => (
                <ChatRow key={c.id} chat={c} active={c.id === props.activeId}
                         menuOpen={menuFor === c.id} renaming={renaming === c.id}
                         deleting={deleting === c.id}
                         onOpen={() => props.onOpen(c.id)}
                         onMenu={(open) => setMenuFor(open ? c.id : null)}
                         onPin={() => { setMenuFor(null); void togglePin(c); }}
                         onRenameStart={() => { setMenuFor(null); setRenaming(c.id); }}
                         onRename={(t) => rename(c, t)}
                         onRenameCancel={() => setRenaming(null)}
                         onDeleteStart={() => { setMenuFor(null); setDeleting(c.id); }}
                         onDelete={() => remove(c)}
                         onDeleteCancel={() => setDeleting(null)} />
              ))}
            </ul>
          </section>
        ))}
      </div>
    </nav>
  );
}

function ChatRow(props: {
  chat: ConversationSummary;
  active: boolean;
  menuOpen: boolean;
  renaming: boolean;
  deleting: boolean;
  onOpen: () => void;
  onMenu: (open: boolean) => void;
  onPin: () => void;
  onRenameStart: () => void;
  onRename: (title: string) => void;
  onRenameCancel: () => void;
  onDeleteStart: () => void;
  onDelete: () => void;
  onDeleteCancel: () => void;
}) {
  const c = props.chat;
  const menu = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const [title, setTitle] = useState(c.title);
  const settled = useRef(false); // Enter or Escape already ended the rename: ignore the blur

  useEffect(() => {
    if (props.menuOpen) menu.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
  }, [props.menuOpen]);

  useEffect(() => {
    if (props.renaming) {
      settled.current = false;
      setTitle(c.title);
      field.current?.select();
    }
  }, [props.renaming, c.title]);

  if (props.renaming) {
    const submit = (e: FormEvent) => {
      e.preventDefault();
      settled.current = true;
      props.onRename(title);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation(); // the widget closes its panel on Escape
        settled.current = true;
        props.onRenameCancel();
      }
    };
    return (
      <li className="ch-item ch-editing">
        <form onSubmit={submit}>
          <label className="ch-visually-hidden" htmlFor={`ch-rename-${c.id}`}>Chat name</label>
          <input id={`ch-rename-${c.id}`} ref={field} value={title} maxLength={80} autoFocus
                 onChange={(e) => setTitle(e.target.value)} onKeyDown={onKey}
                 onBlur={() => {
                   if (!settled.current) props.onRename(title);
                 }} />
        </form>
      </li>
    );
  }

  if (props.deleting) {
    return (
      <li className="ch-item ch-confirm" role="group" aria-label={`Delete ${c.title}?`}>
        <p>Delete this chat?</p>
        <div>
          <button type="button" className="ch-danger" autoFocus onClick={props.onDelete}>Delete</button>
          <button type="button" className="ch-link" onClick={props.onDeleteCancel}>Cancel</button>
        </div>
      </li>
    );
  }

  return (
    <li className={`ch-item${props.active ? " ch-active" : ""}`}>
      <button type="button" className="ch-open" onClick={props.onOpen}
              aria-current={props.active ? "true" : undefined}>
        <span className="ch-title">
          {c.pinned && <span className="ch-star"><StarIcon filled /></span>}
          {c.title}
        </span>
        <span className="ch-time">{chatSubtitle(c)}</span>
      </button>
      <div className="ch-menu-wrap"
           onBlur={(e) => {
             if (!e.currentTarget.contains(e.relatedTarget as Node | null)) props.onMenu(false);
           }}
           onKeyDown={(e) => {
             if (e.key === "Escape" && props.menuOpen) {
               e.stopPropagation(); // close the menu only, not the widget panel
               props.onMenu(false);
             }
           }}>
        <button type="button" className="ch-more" aria-label={`Options for ${c.title}`}
                aria-haspopup="menu" aria-expanded={props.menuOpen}
                onClick={() => props.onMenu(!props.menuOpen)}>
          <MoreIcon />
        </button>
        {props.menuOpen && (
          <div ref={menu} className="ch-menu" role="menu">
            <button type="button" role="menuitem" onClick={props.onPin}>
              <StarIcon filled={c.pinned} /> {c.pinned ? "Unpin" : "Pin"}
            </button>
            <button type="button" role="menuitem" onClick={props.onRenameStart}>
              <EditIcon /> Rename
            </button>
            <button type="button" role="menuitem" className="ch-danger-text" onClick={props.onDeleteStart}>
              <TrashIcon /> Delete
            </button>
          </div>
        )}
      </div>
    </li>
  );
}
