// The chat widget (spec 003 FR-046 – FR-049).
// - The token lives in React state only, never in localStorage/sessionStorage (FR-048).
// - Every answer, follow-up and excerpt is rendered as a React text node, never as HTML
//   or markdown, so markup in a document shows as text and never runs (FR-047).
// - Logout, or any 401 from the API, clears the token and the conversation (FR-049).

import { FormEvent, useEffect, useRef, useState } from "react";
import { ChatResponse, TelegramLink, Unauthorized, chat, connectTelegram, login, logout } from "./api";

type Message =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; response: ChatResponse }
  | { id: number; role: "error"; text: string };

function newSessionId(): string {
  // crypto.randomUUID only exists on https:// or localhost; opened by LAN IP it is missing.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; // version 4
  b[8] = (b[8] & 0x3f) | 0x80; // variant
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export default function App() {
  const [token, setToken] = useState<string | null>(null);
  const [email, setEmail] = useState("");

  const signOut = () => {
    setToken(null);
  };

  if (!token) {
    return <LoginForm onLogin={(t, e) => { setToken(t); setEmail(e); }} />;
  }
  return (
    <ChatView
      key={token}
      token={token}
      email={email}
      onLogout={async () => {
        await logout(token);
        signOut();
      }}
      onUnauthorized={signOut}
    />
  );
}

function LoginForm({ onLogin }: { onLogin: (token: string, email: string) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onLogin(await login(email, password), email);
    } catch {
      setError("Login failed. Check your email and password.");
    } finally {
      setBusy(false);
      setPassword("");
    }
  };

  return (
    <main className="card login">
      <h1>Build_Crew Assistant</h1>
      <form onSubmit={submit}>
        <label>
          Email
          <input type="email" value={email} autoComplete="username" required
                 onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Password
          <input type="password" value={password} autoComplete="current-password" required
                 onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}

function ChatView(props: {
  token: string;
  email: string;
  onLogout: () => void;
  onUnauthorized: () => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const sessionId = useRef(newSessionId());
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);
  const [telegram, setTelegram] = useState<{ link: string | null; error?: string } | null>(null);

  const connect = async () => {
    setTelegram(null);
    try {
      const data: TelegramLink = await connectTelegram(props.token);
      // Only a t.me link is ever shown as a link; anything else is treated as no link.
      const safe = data.telegram_link?.startsWith("https://t.me/") ? data.telegram_link : null;
      setTelegram({ link: safe, error: safe ? undefined : "Telegram is not set up yet." });
    } catch (err) {
      if (err instanceof Unauthorized) {
        props.onUnauthorized();
        return;
      }
      setTelegram({ link: null, error: err instanceof Error ? err.message : "Something went wrong." });
    }
  };

  // Braces matter: newer browsers return a Promise from scrollIntoView, and React would
  // call a returned value as the effect's cleanup ("destroy is not a function").
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  type NewMessage =
    | { role: "user"; text: string }
    | { role: "assistant"; response: ChatResponse }
    | { role: "error"; text: string };
  const add = (m: NewMessage) =>
    setMessages((prev) => [...prev, { ...m, id: nextId.current++ } as Message]);

  const ask = async (e: FormEvent) => {
    e.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    setQuestion("");
    add({ role: "user", text });
    setBusy(true);
    try {
      add({ role: "assistant", response: await chat(props.token, text, sessionId.current) });
    } catch (err) {
      if (err instanceof Unauthorized) {
        props.onUnauthorized(); // drops the token and, with it, this conversation
        return;
      }
      add({ role: "error", text: err instanceof Error ? err.message : "Something went wrong." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="card chat">
      <header>
        <h1>Build_Crew Assistant</h1>
        <span className="who">{props.email}</span>
        <button className="secondary" onClick={connect}>Connect Telegram</button>
        <button className="secondary" onClick={props.onLogout}>Log out</button>
      </header>
      {telegram && (
        <p className="hint">
          {telegram.link ? (
            <>
              Tap to open the bot and finish connecting (valid for 5 minutes):{" "}
              <a href={telegram.link} target="_blank" rel="noopener noreferrer">Open Telegram</a>
            </>
          ) : (
            telegram.error
          )}
        </p>
      )}
      <section className="messages" aria-live="polite">
        {messages.length === 0 && (
          <p className="hint">Ask about company documents or your own records.</p>
        )}
        {messages.map((m) => <MessageView key={m.id} message={m} />)}
        {busy && <p className="hint">Thinking…</p>}
        <div ref={bottom} />
      </section>
      <form className="ask" onSubmit={ask}>
        <input value={question} maxLength={2000} placeholder="Type your question…"
               onChange={(e) => setQuestion(e.target.value)} disabled={busy} />
        <button type="submit" disabled={busy || !question.trim()}>Send</button>
      </form>
    </main>
  );
}

function MessageView({ message }: { message: Message }) {
  if (message.role === "user") return <div className="bubble user">{message.text}</div>;
  if (message.role === "error") return <div className="bubble error">{message.text}</div>;
  const r = message.response;
  return (
    <div className={`bubble assistant ${r.kind}`}>
      <p>{r.answer}</p>
      {r.note && <p className="note">{r.note}</p>}
      {r.citations.length > 0 && (
        <ol className="citations">
          {r.citations.map((c, i) => (
            <li key={i}>
              <strong>{c.document_title}</strong>
              {c.excerpt && <blockquote>{c.excerpt}</blockquote>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
