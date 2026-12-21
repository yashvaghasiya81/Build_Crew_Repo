// Cubegle Assistant chat page (spec 011 US2, FR-012 – FR-019). All text is rendered as React text
// nodes (spec 010 FR-016).

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { ChatResponse, Citation, TelegramLink, Unauthorized, chat, connectTelegram } from "./api";
import { EXAMPLE_QUESTIONS, PRODUCT_NAME, TEXT, greeting, sourceLabel } from "./brand";
import { CopyIcon, LogoMark, LogoutIcon, PlusIcon, SendIcon, TelegramIcon } from "./icons";

type Message =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; response: ChatResponse }
  | { id: number; role: "error"; text: string; question: string };
type NewMessage =
  | { role: "user"; text: string }
  | { role: "assistant"; response: ChatResponse }
  | { role: "error"; text: string; question: string };

function newSessionId(): string {
  // crypto.randomUUID only exists on https:// or localhost; opened by LAN IP it is missing.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40; // version 4
  b[8] = (b[8] & 0x3f) | 0x80; // variant
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function ChatPage(props: {
  token: string;
  email: string;
  onLogout: () => void;
  onUnauthorized: () => void;
}) {
  const [chatNumber, setChatNumber] = useState(0); // bumped by "New chat"
  const [telegram, setTelegram] = useState<{ link: string | null; error?: string } | null>(null);
  const initial = props.email.trim().charAt(0).toUpperCase() || "?";

  // One-time link to the Telegram bot (spec 006 Telegram FR-018).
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

  return (
    <div className="chat-page">
      <header className="topbar">
        <div className="brand">
          <LogoMark size={30} />
          <span className="brand-name">{PRODUCT_NAME}</span>
        </div>
        <div className="topbar-actions">
          <button type="button" className="ghost-button" aria-label={TEXT.newChat}
                  onClick={() => setChatNumber((n) => n + 1)}>
            <PlusIcon /> <span>{TEXT.newChat}</span>
          </button>
          <button type="button" className="ghost-button" aria-label="Connect Telegram" onClick={connect}>
            <TelegramIcon /> <span>Connect Telegram</span>
          </button>
          <span className="account" title={props.email}>
            <span className="avatar" aria-hidden="true">{initial}</span>
            <span className="account-email">{props.email}</span>
          </span>
          <button type="button" className="ghost-button" aria-label={TEXT.logOut} onClick={props.onLogout}>
            <LogoutIcon /> <span>{TEXT.logOut}</span>
          </button>
        </div>
      </header>
      {telegram && (
        <p className="telegram-note" role="status">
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
      <Conversation key={chatNumber} {...props} />
    </div>
  );
}

function Conversation(props: { token: string; email: string; onUnauthorized: () => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const sessionId = useRef(newSessionId());
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    input.current?.focus();
  }, []);

  // Braces matter: newer browsers return a Promise from scrollIntoView, and React would
  // call a returned value as the effect's cleanup ("destroy is not a function").
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  // Grow the question box with its text (CSS caps the height).
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [question]);

  const add = (m: NewMessage) => {
    const id = nextId.current++; // outside the updater: StrictMode runs updaters twice
    setMessages((prev) => [...prev, { ...m, id } as Message]);
  };

  const ask = async (raw: string, fromInput = false) => {
    const text = raw.trim();
    if (!text || busy) return;
    if (fromInput) setQuestion(""); // an example or a retry keeps what the user is typing
    add({ role: "user", text });
    setBusy(true);
    try {
      add({ role: "assistant", response: await chat(props.token, text, sessionId.current) });
    } catch (err) {
      if (err instanceof Unauthorized) {
        props.onUnauthorized(); // drops the token and, with it, this conversation
        return;
      }
      // fetch() rejects with a TypeError when the server can't be reached.
      const message =
        err instanceof TypeError ? TEXT.unreachable
        : err instanceof Error ? err.message
        : TEXT.unreachable;
      add({ role: "error", text: message, question: text });
    } finally {
      setBusy(false);
    }
  };

  const retry = (m: Extract<Message, { role: "error" }>) => {
    // Drop the error and the question just before it, then ask again.
    setMessages((prev) => {
      const at = prev.findIndex((x) => x.id === m.id);
      const from = at > 0 && prev[at - 1].role === "user" ? at - 1 : at;
      return [...prev.slice(0, from), ...prev.slice(at + 1)];
    });
    void ask(m.question);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void ask(question, true);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void ask(question, true);
    }
  };

  return (
    <main className="conversation">
      <div className="messages" aria-live="polite">
        <div className="column">
          {messages.length === 0 && (
            <section className="welcome">
              <h1>{greeting(props.email)}</h1>
              <p>{TEXT.emptyIntro}</p>
              <ul className="examples">
                {EXAMPLE_QUESTIONS.map((q) => (
                  <li key={q}>
                    <button type="button" className="example" onClick={() => void ask(q)}>{q}</button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {messages.map((m) => (
            <MessageView key={m.id} message={m} onRetry={busy ? undefined : retry} />
          ))}
          {busy && (
            <div className="answer-card typing" role="status" aria-label={TEXT.typing}>
              <span /><span /><span />
            </div>
          )}
          <div ref={bottom} />
        </div>
      </div>

      <div className="composer-dock">
        <form className="composer column" onSubmit={submit}>
          <label className="visually-hidden" htmlFor="question">{TEXT.askLabel}</label>
          <textarea id="question" ref={input} rows={1} value={question} maxLength={2000}
                    placeholder={TEXT.askPlaceholder} aria-describedby="key-hint"
                    onChange={(e) => setQuestion(e.target.value)} onKeyDown={onKeyDown} />
          <button type="submit" className="send-button" aria-label={TEXT.send}
                  disabled={busy || !question.trim()}>
            <SendIcon />
          </button>
        </form>
        <p id="key-hint" className="key-hint">{TEXT.keyHint}</p>
      </div>
    </main>
  );
}

function MessageView(props: {
  message: Message;
  onRetry?: (m: Extract<Message, { role: "error" }>) => void;
}) {
  const m = props.message;
  if (m.role === "user") return <p className="bubble-question">{m.text}</p>;
  if (m.role === "error") {
    return (
      <div className="answer-card error-card" role="alert">
        <p>{m.text}</p>
        {props.onRetry && (
          <button type="button" className="text-button" onClick={() => props.onRetry?.(m)}>
            {TEXT.tryAgain}
          </button>
        )}
      </div>
    );
  }
  return <AnswerView response={m.response} />;
}

function AnswerView({ response: r }: { response: ChatResponse }) {
  const [copied, setCopied] = useState(false);
  const canCopy = typeof navigator.clipboard?.writeText === "function";

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(r.answer);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard blocked by the browser: nothing to do.
    }
  };

  return (
    <article className={`answer-card kind-${r.kind}`}>
      <p className="answer-text">{r.answer}</p>
      {r.note && <p className="note">{r.note}</p>}
      {(r.citations.length > 0 || (canCopy && r.kind === "answer")) && (
        <div className="answer-footer">
          {r.citations.length > 0 && <Sources citations={r.citations} />}
          {canCopy && r.kind === "answer" && (
            <button type="button" className="text-button muted" onClick={copy}>
              <CopyIcon /> <span aria-live="polite">{copied ? TEXT.copied : TEXT.copy}</span>
            </button>
          )}
        </div>
      )}
    </article>
  );
}

function Sources({ citations }: { citations: Citation[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="sources">
      <button type="button" className="text-button" aria-expanded={open}
              onClick={() => setOpen((o) => !o)}>
        {open ? TEXT.hideSources : TEXT.sources(citations.length)}
      </button>
      {open && (
        <ol>
          {citations.map((c, i) => (
            <li key={i}>
              <div className="source-head">
                <span className="source-title">{c.document_title}</span>
                <span className={c.kind === "table" ? "tag tag-records" : "tag tag-policy"}>
                  {sourceLabel(c.kind)}
                </span>
              </div>
              {c.excerpt && <blockquote>{c.excerpt}</blockquote>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
