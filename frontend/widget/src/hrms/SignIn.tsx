// CubexHR sign-in page (spec 007 FR-003). Same API and messages as both chat frontends.
import { FormEvent, useEffect, useRef, useState } from "react";
import { LoginRefused, login } from "../api";
import { TEXT } from "../brand";
import { EyeIcon, CubeLogo } from "./icons";
import { COMPANY, HRMS_NAME } from "./sample";

export function SignIn(props: { notice: string | null; onSignedIn: (token: string, email: string) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const messageRef = useRef<HTMLParagraphElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => emailRef.current?.focus(), []);
  useEffect(() => {
    if (error) messageRef.current?.focus();
  }, [error]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const address = email.trim();
      props.onSignedIn(await login(address, password), address);
    } catch (err) {
      setError(err instanceof LoginRefused ? TEXT.loginRefused : "CubexHR can't be reached right now. Try again in a moment.");
      setPassword("");
      setBusy(false);
    }
  };

  const message = error ?? props.notice;

  return (
    <main className="hr-signin">
      <div className="hr-signin-card">
        <div className="hr-brand">
          <CubeLogo size={40} />
          <div>
            <strong>{HRMS_NAME}</strong>
            <span>{COMPANY} · HR workspace</span>
          </div>
        </div>
        <h1>Welcome back</h1>
        <p className="hr-muted">Sign in with your work email to open your HR workspace.</p>
        <form onSubmit={submit} className="hr-form">
          <label className="hr-field">
            {TEXT.email}
            <input ref={emailRef} type="email" name="email" value={email} required autoComplete="username"
                   inputMode="email" spellCheck={false}
                   aria-describedby={message ? "hr-signin-message" : undefined}
                   onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="hr-field">
            {TEXT.password}
            <span className="hr-password">
              <input type={show ? "text" : "password"} name="password" value={password} required
                     autoComplete="current-password"
                     aria-describedby={message ? "hr-signin-message" : undefined}
                     onChange={(e) => setPassword(e.target.value)} />
              <button type="button" className="hr-icon-btn" aria-pressed={show}
                      aria-label={show ? "Hide password" : "Show password"} onClick={() => setShow((s) => !s)}>
                <EyeIcon off={show} />
              </button>
            </span>
          </label>
          {message && (
            <p id="hr-signin-message" ref={messageRef} tabIndex={-1} role="alert"
               className={error ? "hr-message hr-message-error" : "hr-message"}>
              {message}
            </p>
          )}
          <button type="submit" className="hr-btn-primary" disabled={busy} aria-busy={busy}>
            {busy ? TEXT.signingIn : TEXT.signIn}
          </button>
        </form>
        <footer className="hr-muted hr-signin-foot">© 2026 {COMPANY}</footer>
      </div>
    </main>
  );
}
