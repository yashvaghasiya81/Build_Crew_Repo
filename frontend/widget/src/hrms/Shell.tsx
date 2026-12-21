// CubexHR layout: sidebar + top bar around each page (spec 012 FR-004, FR-010).
import { ComponentType, ReactNode, useState } from "react";
import {
  CalendarIcon, ChevronLeftIcon, ClockIcon, CloseIcon, CubeLogo, FolderIcon, GridIcon, InboxIcon,
  LogoutIcon, MenuIcon, UserIcon,
} from "./icons";
import { COMPANY, HRMS_NAME, SAMPLE, displayName, formatDate, initials } from "./sample";

export type Page =
  | "overview" | "profile" | "projects" | "holidays"
  | "attendance" | "requests" | "leave" | "leave-requests";

type Item = { page: Page; label: string; icon: ComponentType; badge?: number };

export const NAV: { section: string; items: Item[] }[] = [
  { section: "Me", items: [
    { page: "overview", label: "Overview", icon: GridIcon },
    { page: "profile", label: "My profile", icon: UserIcon },
    { page: "projects", label: "My projects", icon: FolderIcon },
    { page: "holidays", label: "Holidays", icon: CalendarIcon },
  ] },
  { section: "Attendance", items: [
    { page: "attendance", label: "My attendance", icon: ClockIcon },
    { page: "requests", label: "Requests", icon: InboxIcon, badge: 1 },
  ] },
  { section: "Leave", items: [
    { page: "leave", label: "My leave", icon: CalendarIcon },
    { page: "leave-requests", label: "Leave requests", icon: InboxIcon },
  ] },
];

export function pageLabel(page: Page): string {
  if (page === "overview") return "Dashboard";
  return NAV.flatMap((s) => s.items).find((i) => i.page === page)?.label ?? "";
}

export function Avatar({ email, size = "md", online }: { email: string; size?: "sm" | "md" | "xl"; online?: boolean }) {
  return (
    <span className={`hr-avatar hr-avatar-${size}`} aria-hidden="true">
      {initials(email)}
      {online && <span className="hr-online" />}
    </span>
  );
}

export function Shell(props: {
  email: string;
  page: Page;
  onNavigate: (page: Page) => void;
  onLogout: () => void;
  children: ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const name = displayName(props.email) ?? props.email;
  const today = new Date();

  const go = (page: Page) => {
    props.onNavigate(page);
    setMenuOpen(false);
  };

  return (
    <div className={`hr-shell${collapsed ? " hr-collapsed" : ""}`}>
      <aside className={`hr-sidebar${menuOpen ? " hr-sidebar-open" : ""}`} aria-label="Main menu">
        <div className="hr-sidebar-head">
          <CubeLogo size={38} />
          <div className="hr-sidebar-brand">
            <strong>{COMPANY}</strong>
            <span>HR workspace</span>
          </div>
          <button type="button" className="hr-icon-btn hr-collapse" aria-label={collapsed ? "Expand menu" : "Collapse menu"}
                  onClick={() => setCollapsed((c) => !c)}>
            <ChevronLeftIcon />
          </button>
          <button type="button" className="hr-icon-btn hr-menu-close" aria-label="Close menu"
                  onClick={() => setMenuOpen(false)}>
            <CloseIcon />
          </button>
        </div>
        <nav className="hr-nav">
          {NAV.map((s) => (
            <div key={s.section} className="hr-nav-section">
              <p className="hr-nav-title">{s.section}</p>
              <ul>
                {s.items.map((item) => (
                  <li key={item.page}>
                    <button type="button" className={`hr-nav-item${props.page === item.page ? " hr-nav-current" : ""}`}
                            aria-current={props.page === item.page ? "page" : undefined}
                            title={item.label}
                            onClick={() => go(item.page)}>
                      <item.icon />
                      <span className="hr-nav-label">{item.label}</span>
                      {item.badge !== undefined && <span className="hr-badge">{item.badge}</span>}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="hr-sidebar-foot">
          <Avatar email={props.email} size="sm" />
          <div className="hr-sidebar-who">
            <strong>{name}</strong>
            <span>{SAMPLE.designation}</span>
          </div>
        </div>
        <div className="hr-sidebar-mark">
          <span className="hr-mark-name">Cubex<b>HR</b></span>
          <span className="hr-muted">People first, always.</span>
        </div>
      </aside>
      {menuOpen && <div className="hr-scrim" onClick={() => setMenuOpen(false)} />}

      <div className="hr-main">
        <header className="hr-topbar">
          <button type="button" className="hr-icon-btn hr-menu-btn" aria-label="Open menu" onClick={() => setMenuOpen(true)}>
            <MenuIcon />
          </button>
          <div className="hr-topbar-title">
            <span className="hr-muted">{formatDate(today, { weekday: "long", day: "numeric", month: "short" })}</span>
            <h1>{pageLabel(props.page)}</h1>
          </div>
          <div className="hr-topbar-actions">
            <span className="hr-role">{SAMPLE.role}</span>
            <span title={props.email}><Avatar email={props.email} /></span>
            <button type="button" className="hr-btn-ghost" onClick={props.onLogout}>
              <LogoutIcon /> <span>Log out</span>
            </button>
          </div>
        </header>
        <main className="hr-content" id="hr-content">{props.children}</main>
      </div>
      <span className="hr-sr-only">{HRMS_NAME}</span>
    </div>
  );
}
