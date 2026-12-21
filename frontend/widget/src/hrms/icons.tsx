// CubexHR inline icons: one 24 px stroke style, no icon library (spec 007).
import type { ReactNode } from "react";

function Svg({ children, size = 20 }: { children: ReactNode; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {children}
    </svg>
  );
}

export const GridIcon = () => (
  <Svg><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
    <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></Svg>
);
export const UserIcon = () => (
  <Svg><circle cx="12" cy="8" r="4" /><path d="M4.5 20.5c1.2-3.6 4-5.5 7.5-5.5s6.3 1.9 7.5 5.5" /></Svg>
);
export const FolderIcon = () => (
  <Svg><path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" /></Svg>
);
export const CalendarIcon = () => (
  <Svg><rect x="3.5" y="5" width="17" height="15.5" rx="2" /><path d="M3.5 10h17M8 3v4M16 3v4" />
    <path d="M8 14h.01M12 14h.01M16 14h.01M8 17.5h.01M12 17.5h.01" /></Svg>
);
export const ClockIcon = () => (
  <Svg><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></Svg>
);
export const InboxIcon = () => (
  <Svg><path d="M3.5 13.5 6 5.5h12l2.5 8v5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" /><path d="M3.5 13.5H8l1.5 2.5h5l1.5-2.5h4.5" /></Svg>
);
export const ChevronLeftIcon = () => <Svg size={18}><path d="m14.5 6-6 6 6 6" /></Svg>;
export const BellIcon = () => (
  <Svg><path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z" /><path d="M10 20.5a2 2 0 0 0 4 0" /></Svg>
);
export const HelpIcon = () => (
  <Svg><circle cx="12" cy="12" r="8.5" /><path d="M9.6 9.5a2.5 2.5 0 1 1 3.4 2.3c-.7.3-1 .8-1 1.5v.5" /><path d="M12 17h.01" /></Svg>
);
export const LogoutIcon = () => (
  <Svg size={18}><path d="M14 4.5h3.5a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H14" /><path d="M10 16l-4-4 4-4M6 12h9" /></Svg>
);
export const MenuIcon = () => <Svg><path d="M4 7h16M4 12h16M4 17h16" /></Svg>;
export const CloseIcon = () => <Svg><path d="M6 6l12 12M18 6 6 18" /></Svg>;
export const CheckIcon = () => <Svg size={18}><path d="m5.5 12.5 4 4 9-9" /></Svg>;
export const LaptopIcon = () => (
  <Svg size={18}><rect x="4.5" y="5" width="15" height="10" rx="1.5" /><path d="M2.5 19h19" /></Svg>
);
export const PhoneIcon = () => <Svg size={18}><rect x="7" y="3" width="10" height="18" rx="2" /><path d="M11 17.5h2" /></Svg>;
export const SearchIcon = () => <Svg><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></Svg>;
export const EyeIcon = ({ off }: { off?: boolean }) => (
  <Svg>
    <path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z" />
    <circle cx="12" cy="12" r="3" />
    {off && <path d="M4 4l16 16" />}
  </Svg>
);
export const FingerprintIcon = () => (
  <svg width="38" height="38" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
       strokeLinecap="round" aria-hidden="true">
    <path d="M7.5 5.2A8 8 0 0 1 20 12v1" />
    <path d="M4.5 9A8 8 0 0 0 4 12v3" />
    <path d="M8 19v-7a4 4 0 0 1 8 0v2" />
    <path d="M12 12v8" />
    <path d="M16 17.5V20" />
  </svg>
);

/** CubexHR mark: an indigo hexagonal cube with an "H". */
export function CubeLogo({ size = 36 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <defs>
        <linearGradient id="hr-cube-a" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#8B7BFF" />
          <stop offset="1" stopColor="#4B3BE6" />
        </linearGradient>
      </defs>
      <path d="M20 2 36 11v18L20 38 4 29V11z" fill="url(#hr-cube-a)" />
      <path d="M20 2 36 11 20 20 4 11z" fill="#A99FFF" opacity=".55" />
      <path d="M14.5 18v12M25.5 18v12M14.5 24h11" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}
