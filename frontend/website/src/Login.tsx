// Cubegle Assistant sign-in page (spec 011 US1, FR-007 – FR-011). Layout follows the owner's reference:
// form on the left of a white card, a rounded indigo panel on the right.

import { FormEvent, useEffect, useRef, useState } from "react";
import { LoginRefused, login } from "./api";
import { PRODUCT_NAME, TEXT, sourceLabel } from "./brand";
import { EyeIcon, LogoMark } from "./icons";

export function Login(props: { notice: string | null; onLogin: (token: string, email: string) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);
  useEffect(() => {
    if (error) errorRef.current?.focus(); // FR-009: focus moves to the message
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
    <div className="login-page">
      <div className="login-card">
        <section className="login-form-side">
          <header className="brand">
            <LogoMark size={36} />
            <span className="brand-name">{PRODUCT_NAME}</span>
          </header>

          <form className="login-form" onSubmit={submit} noValidate={false}>
            <h1>{TEXT.welcome}</h1>
            <p className="login-hint">{TEXT.signInHint}</p>

            <label className="field">
              <span>{TEXT.email}</span>
              <input ref={emailRef} type="email" name="email" value={email} required
                     autoComplete="username" inputMode="email" spellCheck={false}
                     aria-describedby={message ? "login-message" : undefined}
                     onChange={(e) => setEmail(e.target.value)} />
            </label>

            <label className="field">
              <span>{TEXT.password}</span>
              <span className="password">
                <input type={showPassword ? "text" : "password"} name="password" value={password}
                       required autoComplete="current-password"
                       aria-describedby={message ? "login-message" : undefined}
                       onChange={(e) => setPassword(e.target.value)} />
                <button type="button" className="icon-button"
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        aria-pressed={showPassword}
                        onClick={() => setShowPassword((s) => !s)}>
                  <EyeIcon off={showPassword} />
                </button>
              </span>
            </label>

            {message && (
              <p id="login-message" ref={errorRef} tabIndex={-1} role="alert"
                 className={error ? "form-message error" : "form-message"}>
                {message}
              </p>
            )}

            <button type="submit" className="primary-button" disabled={busy} aria-busy={busy}>
              {busy ? TEXT.signingIn : TEXT.signIn}
            </button>
          </form>

          <footer className="login-footer">© 2026 {PRODUCT_NAME}</footer>
        </section>

        <aside className="login-panel" aria-label={`About ${PRODUCT_NAME}`}>
          <div className="panel-copy">
            <h2>Answers to your work questions, with the source behind them.</h2>
            <p>Ask about leave, travel and other policies, or check your own leave. Every answer
               shows the document or record it came from, and only what you're allowed to see.</p>
          </div>
          <SamplePreview />
        </aside>
      </div>
    </div>
  );
}

/** Illustration of a real answer, in place of the reference's dashboard screenshot. */
function SamplePreview() {
  return (
    <figure className="preview" aria-hidden="true">
      <div className="preview-window">
        <div className="preview-bar">
          <LogoMark size={20} />
          <span>{PRODUCT_NAME}</span>
        </div>
        <div className="preview-body">
          <p className="bubble-question">How many leave days do I have left?</p>
          <div className="answer-card">
            <p>You have 12 of your 20 annual leave days left this year. Unused days carry over up
               to 5 days, as set out in the leave policy.</p>
            <div className="preview-sources">
              <span className="tag tag-records">{sourceLabel("table")}</span>
              <span className="tag tag-policy">{sourceLabel("document")}</span>
            </div>
          </div>
        </div>
      </div>
      <figcaption>Example answer</figcaption>
    </figure>
  );
}
