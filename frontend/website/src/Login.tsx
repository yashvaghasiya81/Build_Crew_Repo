// Cubegle Assistant sign-in page (spec 011 US1, FR-007 – FR-011), "Folio" look: sample document
// pages on the left (Showcase.tsx), the form on the right.

import { FormEvent, useEffect, useRef, useState } from "react";
import { AuthConfig, LoginRefused, SSO_ORIGIN, authConfig, login } from "./api";
import { PRODUCT_NAME, TEXT } from "./brand";
import { EyeIcon, LogoMark } from "./icons";
import { Showcase } from "./Showcase";
import { SSO_TEXT, signInWithSso, validCompany } from "./sso";

// The company slug is not a secret; remembering it saves typing. Tokens are never stored.
const COMPANY_KEY = "build-crew-company";

function rememberedCompany(): string {
  try {
    return localStorage.getItem(COMPANY_KEY) ?? "cubegle";
  } catch {
    return "cubegle";
  }
}

export function Login(props: { notice: string | null; onLogin: (token: string, email: string) => void }) {
  const [company, setCompany] = useState(rememberedCompany);
  const [config, setConfig] = useState<AuthConfig>({ password_login: true, sso: true });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [wantPassword, setWantPassword] = useState(false);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    authConfig().then(setConfig);
  }, []);

  // With SSO on, the password fields wait behind "Use your password instead" (FR-021).
  const passwordOpen = config.password_login && (wantPassword || !config.sso);
  useEffect(() => {
    if (passwordOpen) emailRef.current?.focus();
  }, [passwordOpen]);

  const companyOk = validCompany(company);

  const sso = () => {
    if (busy || !companyOk) return;
    const slug = company.trim().toLowerCase();
    try {
      localStorage.setItem(COMPANY_KEY, slug);
    } catch {
      // storage off: nothing to remember
    }
    setBusy(true);
    setError(null);
    setWaiting(true);
    // Opened inside the click handler, so the browser allows the popup.
    signInWithSso(slug, SSO_ORIGIN)
      .then(({ token, email: who }) => props.onLogin(token, who))
      .catch((err: Error) => setError(err.message))
      .finally(() => {
        setBusy(false);
        setWaiting(false);
      });
  };
  useEffect(() => {
    if (error) errorRef.current?.focus(); // FR-009: focus moves to the message
  }, [error]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const tenant = companyOk ? company.trim().toLowerCase() : undefined;
      props.onLogin(await login(email.trim(), password, tenant), email.trim());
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
      <section className="login-form-side">
        <header className="brand">
          <LogoMark size={36} />
          <span className="brand-name">{PRODUCT_NAME}</span>
        </header>

        <form className="login-form" onSubmit={submit} noValidate={false}>
          <h1>{TEXT.welcome}</h1>
          <p className="login-hint">{TEXT.signInHint}</p>

          <label className="field">
            <span>{SSO_TEXT.company}</span>
            <input type="text" name="company" value={company} required autoComplete="organization"
                   spellCheck={false} aria-describedby="company-hint"
                   onChange={(e) => setCompany(e.target.value)} />
            <small id="company-hint" className="field-hint">{SSO_TEXT.companyHint}</small>
          </label>

          {config.sso && (
            <button type="button" className="primary-button" disabled={busy || !companyOk}
                    aria-busy={waiting} onClick={sso}>
              {waiting ? SSO_TEXT.waiting : SSO_TEXT.signInSso}
            </button>
          )}

          {config.password_login && config.sso && (passwordOpen
            ? <p className="divider"><span>{SSO_TEXT.or}</span></p>
            : (
              <button type="button" className="text-button use-password" onClick={() => setWantPassword(true)}>
                {SSO_TEXT.usePassword}
              </button>
            ))}

          {passwordOpen && <>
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

          </>}

          {message && (
            <p id="login-message" ref={errorRef} tabIndex={-1} role="alert"
               className={error ? "form-message error" : "form-message"}>
              {message}
            </p>
          )}

          {passwordOpen && (
            <button type="submit" className={config.sso ? "secondary-button" : "primary-button"}
                    disabled={busy} aria-busy={busy && !waiting}>
              {busy && !waiting ? TEXT.signingIn : TEXT.signIn}
            </button>
          )}
        </form>

        <footer className="login-footer">
          <span>© 2026 {PRODUCT_NAME}</span>
          <a href="/legal/terms-of-service.md">Terms</a>
          <a href="/legal/privacy-policy.md">Privacy</a>
          <a href="/legal/data-processing-agreement.md">DPA</a>
          <a href="/legal/subprocessors.md">Subprocessors</a>
        </footer>
      </section>

      <Showcase />
    </div>
  );
}
