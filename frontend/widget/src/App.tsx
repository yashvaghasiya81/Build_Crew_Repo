// The chat widget shell: launcher button, panel, login (spec 010, restyled by spec 011).
// - The token lives in React state only, never in localStorage/sessionStorage (005 FR-017).
//   Closing the panel keeps it (the panel is hidden, not unmounted); a page reload drops it.
// - Logout, or any 401 from the API, clears the token and the conversation (005 FR-018);
//   a 401 also shows the "session ended" note on the login form (006 FR-020).
// - All text is rendered as React text nodes (005 FR-016); see Chat.tsx.
// - Host mode (spec 012, `data-host-session`): the sign-in comes from the host page through
//   hostSession; no login form, no Log out here, no chat button until a session is set. A 401
//   clears it and tells the host; the host clearing it closes the panel and drops the chat.
// - Chat history (spec 014): the header's history button swaps the chat for the "Recent chats"
//   list; opening a chat there loads it back into the panel. The current chat stays mounted
//   (hidden) while the list is shown, so going back keeps it as it was.
// - Frame mode (spec 018, frame.tsx): the panel is alone in an iframe on a customer website. It is
//   always open, signs in with SSO, and the page (widget.js) owns the chat button and closing.

import { FormEvent, KeyboardEvent, ReactNode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { LoginRefused, Unauthorized, login, logout } from "./api";
import { TEXT } from "./brand";
import { ChatView, Message, toMessages } from "./Chat";
import { ChatHistory, HistoryIcon } from "./ChatHistory";
import { getConversation, newChatId } from "./history";
import { hostSession } from "./hostSession";
import { SsoSignIn } from "./SsoSignIn";
import { ChatIcon, CloseIcon, EyeIcon, LogoMark, LogoutIcon, PlusIcon } from "./icons";

export type FrameMode = { tenant: string; logo: ReactNode; onClose: () => void };

export default function App({ title, hostMode = false, frame }: {
  title: string; hostMode?: boolean; frame?: FrameMode;
}) {
  const [open, setOpen] = useState(frame !== undefined);
  const [ownToken, setToken] = useState<string | null>(null);
  const [ownEmail, setEmail] = useState("");
  const host = useSyncExternalStore(hostSession.subscribe, hostSession.get);
  const token = hostMode ? host?.token ?? null : ownToken;
  const email = hostMode ? host?.email ?? "" : ownEmail;
  const [notice, setNotice] = useState<string | null>(null);
  // The chat on screen, tied to the token it belongs to: after a sign-out or a different
  // sign-in it is never shown again (a fresh chat replaces it).
  const [current, setCurrent] = useState<{ token: string | null; id: string; messages: Message[] }>(
    () => ({ token, id: newChatId(), messages: [] }),
  );
  const [view, setView] = useState<"chat" | "history">("chat");
  const [refreshKey, setRefreshKey] = useState(0); // bumped when an answer is saved
  const [openError, setOpenError] = useState<string | null>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  // Move focus into the panel when it opens (first field, or the question box).
  useEffect(() => {
    if (open) {
      const area = panel.current?.querySelector<HTMLElement>(view === "history" ? ".bc-history" : ".bc-body");
      area?.querySelector<HTMLElement>("input, textarea")?.focus();
    }
  }, [open, token, current.id, view]);

  // A new token (sign-in, another user, sign-out) always starts from a fresh, empty chat.
  useEffect(() => {
    if (current.token !== token) {
      setCurrent({ token, id: newChatId(), messages: [] });
      setView("chat");
      setOpenError(null);
    }
  }, [token, current.token]);

  const startNew = () => {
    setOpenError(null);
    setCurrent({ token, id: newChatId(), messages: [] });
    setView("chat");
  };

  const onUnauthorized = () => {
    if (hostMode) hostSession.expired();
    else {
      setNotice(TEXT.sessionEnded);
      signOut();
    }
  };

  const openChat = async (id: string) => {
    setOpenError(null);
    if (!token) return;
    if (id === current.id) {
      setView("chat");
      return;
    }
    try {
      const detail = await getConversation(token, id);
      if (!detail) {
        setRefreshKey((n) => n + 1); // gone (deleted elsewhere): refresh the list
        return;
      }
      setCurrent({ token, id, messages: toMessages(detail.turns) });
      setView("chat");
    } catch (err) {
      if (err instanceof Unauthorized) onUnauthorized();
      else setOpenError("That chat couldn't be opened. Try again in a moment.");
    }
  };

  const close = () => {
    if (frame) return frame.onClose();
    setOpen(false);
    launcher.current?.focus();
  };

  const signOut = () => {
    setToken(null);
    setEmail("");
  };

  // Host signed out (or a 401 cleared the host session): close the panel.
  useEffect(() => {
    if (hostMode && !host) setOpen(false);
  }, [hostMode, host]);

  if (hostMode && !host) return null; // nobody signed in on the host page: no chat button

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "Escape") close();
  };

  return (
    <>
      <div
        ref={panel}
        className="bc-panel"
        role="dialog"
        aria-label={title}
        hidden={!open}
        onKeyDown={onKeyDown}
      >
        <header className="bc-header">
          {frame ? frame.logo : <LogoMark size={30} />}
          <div className="bc-header-text">
            <h1>{title}</h1>
            {token && <span className="bc-who">{email}</span>}
          </div>
          {token && (
            <button type="button" className={`bc-icon-btn${view === "history" ? " bc-icon-btn-on" : ""}`}
                    aria-label="Recent chats" title="Recent chats" aria-pressed={view === "history"}
                    onClick={() => setView((v) => (v === "history" ? "chat" : "history"))}>
              <HistoryIcon />
            </button>
          )}
          {token && (
            <button type="button" className="bc-icon-btn" aria-label={TEXT.newChat} title={TEXT.newChat}
                    onClick={startNew}>
              <PlusIcon />
            </button>
          )}
          {token && !hostMode && (
            // In host mode the host page owns Log out (spec 012 FR-013).
            <button type="button" className="bc-icon-btn" aria-label={TEXT.logOut} title={TEXT.logOut}
                    onClick={async () => { await logout(token); signOut(); }}>
              <LogoutIcon />
            </button>
          )}
          <button type="button" className="bc-icon-btn" aria-label="Close chat" title="Close"
                  onClick={close}>
            <CloseIcon />
          </button>
        </header>

        {token ? (
          <>
            {openError && <p className="bc-open-error" role="alert">{openError}</p>}
            <div className="bc-body" hidden={view === "history"}>
              {current.token === token && (
                <ChatView key={`${token}:${current.id}`} token={token} email={email}
                          sessionId={current.id} initial={current.messages}
                          onUnauthorized={onUnauthorized}
                          onSaved={() => setRefreshKey((n) => n + 1)} />
              )}
            </div>
            {view === "history" && (
              <div className="bc-history">
                <ChatHistory token={token} activeId={current.id} refreshKey={refreshKey}
                             onOpen={(id) => void openChat(id)} onNew={startNew}
                             onDeleted={(id) => { if (id === current.id) startNew(); }}
                             onUnauthorized={onUnauthorized} />
              </div>
            )}
          </>
        ) : frame ? (
          <SsoSignIn tenant={frame.tenant} title={title} notice={notice}
                     onLogin={(t, e) => { setNotice(null); setToken(t); setEmail(e); }} />
        ) : (
          <LoginForm notice={notice}
                     onLogin={(t, e) => { setNotice(null); setToken(t); setEmail(e); }} />
        )}
        {frame && (
          <p className="fr-legal">
            <a href="/legal/terms-of-service.md" target="_blank" rel="noopener">Terms</a> ·{" "}
            <a href="/legal/privacy-policy.md" target="_blank" rel="noopener">Privacy</a>
          </p>
        )}
      </div>

      {!frame && <button
        ref={launcher}
        type="button"
        className={`bc-launcher${open ? " bc-launcher-open" : ""}`}
        aria-label={open ? "Close chat" : `Open ${title}`}
        aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}
      >
        {open ? <CloseIcon /> : <ChatIcon />}
      </button>}
    </>
  );
}

function LoginForm(props: { notice: string | null; onLogin: (token: string, email: string) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const errorRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      props.onLogin(await login(email.trim(), password), email.trim());
    } catch (err) {
      setError(err instanceof LoginRefused ? TEXT.loginRefused : TEXT.unreachable);
      setPassword(""); // keep the email, clear the password
    } finally {
      setBusy(false);
    }
  };

  const message = error ?? props.notice;

  return (
    <form className="bc-login" onSubmit={submit}>
      <div className="bc-welcome">
        <h2>{TEXT.welcome}</h2>
        <p>{TEXT.signInHint}</p>
      </div>
      <label className="bc-field">
        {TEXT.email}
        <input type="email" name="email" value={email} autoComplete="username" required
               inputMode="email" spellCheck={false}
               aria-describedby={message ? "bc-login-message" : undefined}
               onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="bc-field">
        {TEXT.password}
        <span className="bc-password">
          <input type={showPassword ? "text" : "password"} name="password" value={password}
                 autoComplete="current-password" required
                 aria-describedby={message ? "bc-login-message" : undefined}
                 onChange={(e) => setPassword(e.target.value)} />
          <button type="button" className="bc-icon-btn"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((s) => !s)}>
            <EyeIcon off={showPassword} />
          </button>
        </span>
      </label>
      {message && (
        <p id="bc-login-message" ref={errorRef} tabIndex={-1} role="alert"
           className={error ? "bc-message bc-message-error" : "bc-message"}>
          {message}
        </p>
      )}
      <button type="submit" className="bc-primary-btn" disabled={busy} aria-busy={busy}>
        {busy ? TEXT.signingIn : TEXT.signIn}
      </button>
    </form>
  );
}
