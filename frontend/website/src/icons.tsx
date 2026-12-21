// Small inline icons (no icon library). Decorative: buttons carry their own aria-label.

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
    <rect width="32" height="32" rx="9" fill="var(--c-primary)" />
    <path d="M21.5 11.2a7.5 7.5 0 1 0 0 9.6" fill="none" stroke="var(--c-on-primary)"
          strokeWidth="3.2" strokeLinecap="round" />
    <circle cx="16.4" cy="16" r="2.4" fill="var(--c-on-primary)" />
  </svg>
);
