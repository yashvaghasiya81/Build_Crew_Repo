// Small inline icons (no icon library). Decorative: buttons carry their own aria-label.

import type { CSSProperties } from "react";

const base = {
  width: 18,
  height: 18,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

export const ChatIcon = () => (
  <svg {...base} width={26} height={26}>
    <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z" />
  </svg>
);
export const CloseIcon = () => (
  <svg {...base}><path d="M6 6l12 12M18 6L6 18" /></svg>
);
export const PlusIcon = () => (
  <svg {...base}><path d="M12 5v14M5 12h14" /></svg>
);
export const LogoutIcon = () => (
  <svg {...base}><path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10" /></svg>
);
export const SendIcon = () => (
  <svg {...base}><path d="M4 12l16-8-6 16-2-7-8-1z" /></svg>
);
/** Telegram's mark: a white paper plane on a blue circle, so the button reads as Telegram
 *  even when its label is hidden on phones. */
export const TelegramIcon = () => (
  <svg width={20} height={20} viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="12" fill="#229ED9" />
    <path
      fill="#fff"
      d="M5.4 11.7l11.6-4.5c.5-.2 1 .1.8.9l-2 9.3c-.1.7-.5.8-1.1.5l-3-2.2-1.5 1.4c-.2.2-.3.3-.6.3l.2-3.1 5.6-5.1c.2-.2 0-.3-.4-.1l-6.9 4.4-3-.9c-.6-.2-.7-.6.3-.9z"
    />
  </svg>
);
export const CopyIcon = () => (
  <svg {...base} width={14} height={14}>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15V5a2 2 0 0 1 2-2h8" />
  </svg>
);
export const EyeIcon = ({ off }: { off: boolean }) => (
  <svg {...base}>
    <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
    <circle cx="12" cy="12" r="3" />
    {off && <path d="M4 4l16 16" />}
  </svg>
);

/** Cubegle Assistant mark: an open "C" around a dot (a person being answered), on a rounded square. */
export const LogoMark = ({ size = 32 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
    <rect width="32" height="32" rx="8" fill="var(--c-primary)" />
    <path d="M21.5 11.2a7.5 7.5 0 1 0 0 9.6" fill="none" stroke="var(--c-on-primary)"
          strokeWidth="3.2" strokeLinecap="round" />
    <circle cx="16.4" cy="16" r="2.4" fill="var(--c-on-primary)" />
  </svg>
);

/** Three document pages taking turns at the front (folio.css); `busy` turns them faster. */
export const FolioPages = ({ size = 44, busy = false }: { size?: number; busy?: boolean }) => (
  <span className={busy ? "folio-pages folio-busy" : "folio-pages"} aria-hidden="true"
        style={{ "--size": `${size}px` } as CSSProperties}>
    <i /><i /><i />
  </span>
);

export const DocIcon = () => (
  <svg {...base}><path d="M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6" /></svg>
);
export const UsersIcon = () => (
  <svg {...base}><path d="M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-4 3-7 7-7s7 3 7 7M16 4a4 4 0 0 1 0 7M18 14c3 1 4 4 4 7" /></svg>
);
export const GroupsIcon = () => (
  <svg {...base}><path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z" /></svg>
);
export const WidgetIcon = () => (
  <svg {...base}><path d="M4 5h16v11H10l-5 4v-4H4z" /></svg>
);
export const UsageIcon = () => (
  <svg {...base}><path d="M5 20v-9M12 20V4M19 20v-6" /></svg>
);
export const UploadIcon = () => (
  <svg {...base} width={26} height={26}><path d="M12 16V4M7 9l5-5 5 5M4 20h16" /></svg>
);
export const SearchIcon = () => (
  <svg {...base}><path d="M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM16 16l5 5" /></svg>
);
