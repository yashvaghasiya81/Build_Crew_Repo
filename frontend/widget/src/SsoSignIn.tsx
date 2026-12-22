// Sign-in for the customer-website frame (spec 018 FR-004): opens the company's SSO window
// (spec 016), which hands back only the app token, accepted only from our own origin and window.

import { useEffect, useRef, useState } from "react";
import { FolioPages } from "./icons";

const IDLE = "";
const WAITING = "Finish signing in in the window that opened…";

export function SsoSignIn(props: {
  tenant: string;
  title: string;
  notice: string | null;
  onLogin: (token: string, email: string) => void;
}) {
  const [note, setNote] = useState(IDLE);
  const stop = useRef<() => void>(() => {});
  useEffect(() => () => stop.current(), []);

  const start = () => {
    stop.current();
    const popup = window.open(
      `/sso/login.html?tenant=${encodeURIComponent(props.tenant)}&origin=${encodeURIComponent(location.origin)}`,
      "build-crew-sso", "width=480,height=640");
    if (!popup) {
      setNote("Your browser blocked the sign-in window. Allow pop-ups and try again.");
      return;
    }
    setNote(WAITING);
    const onMessage = (e: MessageEvent) => {
      if (e.origin !== location.origin || e.source !== popup) return;
      if (e.data?.type === "build-crew-sso" && typeof e.data.access_token === "string") {
        stop.current();
        props.onLogin(e.data.access_token, typeof e.data.email === "string" ? e.data.email : "");
      } else if (e.data?.type === "build-crew-sso-error") {
        stop.current();
        setNote("Sign-in didn't complete. Try again.");
      }
    };
    // The window may close just before its message is handled: wait one more tick before giving up.
    let closedOnce = false;
    const timer = setInterval(() => {
      if (!popup.closed) return;
      if (closedOnce) { stop.current(); setNote(IDLE); }
      closedOnce = true;
    }, 500);
    window.addEventListener("message", onMessage);
    stop.current = () => {
      clearInterval(timer);
      window.removeEventListener("message", onMessage);
    };
  };

  return (
    <div className="fr-signin">
      <FolioPages size={84} />
      <h2>{props.title}</h2>
      <p>{props.notice ?? "Sign in with your company account to ask questions."}</p>
      <button type="button" className="bc-primary-btn" disabled={note === WAITING} onClick={start}>
        Sign in
      </button>
      <p className="fr-note" role="status">{note}</p>
    </div>
  );
}
