// The conversation inside the widget panel (spec 010, wording and look from spec 011; saved and
// reopened from the chat history by spec 014).
// Every answer, follow-up and excerpt is rendered as a React text node, never as HTML or
// markdown, so markup in a document shows as text and never runs (005 FR-016).

import { FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { ChatResponse, Citation, Unauthorized, chat, suggestions } from "./api";
import { TEXT, greeting, sourceLabel } from "./brand";
import { SavedTurn, turnResponse } from "./history";
import { CopyIcon, FolioPages, SendIcon } from "./icons";

export type Message =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; response: ChatResponse }
  | { id: number; role: "error"; text: string; question: string };

type NewMessage =
  | { role: "user"; text: string }
  | { role: "assistant"; response: ChatResponse }
  | { role: "error"; text: string; question: string };

/** A saved chat's turns as messages: each question, then the answer that was shown (spec 014). */
export function toMessages(turns: SavedTurn[]): Message[] {
  return turns.flatMap((t, i): Message[] => [
    { id: 2 * i + 1, role: "user", text: t.question },
    { id: 2 * i + 2, role: "assistant", response: turnResponse(t) },
  ]);
}

export function ChatView(props: {
  token: string;
  email: string;
  /** The chat's id: the API session id and the saved-history id (spec 014). */
  sessionId: string;
  /** Messages of a reopened saved chat; empty for a new one. */
  initial: Message[];
  onUnauthorized: () => void;
  /** An answer came back, so the chat was saved: refresh the history list. */
  onSaved: () => void;
}) {
  const [messages, setMessages] = useState<Message[]>(props.initial);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [examples, setExamples] = useState<string[]>([]);
  const nextId = useRef(props.initial.length + 1);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  // Example questions for a new, empty chat; a click asks them.
  useEffect(() => {
    if (props.initial.length > 0) return;
    let live = true;
    suggestions(props.token).then(
      (list) => { if (live) setExamples(list); },
      () => { if (live) props.onUnauthorized(); },
    );
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.token]);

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
    if (el.scrollHeight) el.style.height = `${el.scrollHeight}px`; // 0 while the panel is closed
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
      add({ role: "assistant", response: await chat(props.token, text, props.sessionId) });
      props.onSaved();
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
    <>
      <section className="bc-messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="bc-empty">
            <FolioPages size={84} />
            <h2>{greeting(props.email)}</h2>
            <p>{TEXT.emptyIntro}</p>
            <div className="bc-examples">
              {examples.map((q) => (
                <button key={q} type="button" className="bc-chip" onClick={() => void ask(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <MessageView key={m.id} message={m} onRetry={busy ? undefined : retry} />
        ))}
        {busy && (
          <div className="folio-finding" role="status" aria-label={TEXT.typing}>
            <FolioPages size={44} busy /> <span aria-hidden="true">{TEXT.finding}</span>
          </div>
        )}
        <div ref={bottom} />
      </section>

      <form className="bc-ask" onSubmit={submit}>
        <label className="bc-visually-hidden" htmlFor="bc-question">{TEXT.askLabel}</label>
        <textarea
          id="bc-question"
          ref={input}
          rows={1}
          value={question}
          maxLength={2000}
          placeholder={TEXT.askPlaceholder}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className="bc-send" aria-label={TEXT.send}
                disabled={busy || !question.trim()}>
          <SendIcon />
        </button>
      </form>
      <p className="bc-footnote">{TEXT.keyHint}</p>
    </>
  );
}

function MessageView(props: {
  message: Message;
  onRetry?: (m: Extract<Message, { role: "error" }>) => void;
}) {
  const m = props.message;
  if (m.role === "user") return <div className="bc-bubble bc-user">{m.text}</div>;
  if (m.role === "error") {
    return (
      <div className="bc-bubble bc-error" role="alert">
        <p>{m.text}</p>
        {props.onRetry && (
          <button type="button" className="bc-link-btn" onClick={() => props.onRetry?.(m)}>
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
    <div className={`bc-bubble bc-assistant bc-kind-${r.kind}`}>
      <p>{r.answer}</p>
      {r.note && <p className="bc-note">{r.note}</p>}
      {r.citations.length > 0 && <Sources citations={r.citations} />}
      {canCopy && r.kind === "answer" && (
        <div className="bc-actions">
          <button type="button" className="bc-link-btn" onClick={copy}>
            <CopyIcon /> <span aria-live="polite">{copied ? TEXT.copied : TEXT.copy}</span>
          </button>
        </div>
      )}
    </div>
  );
}

function Sources({ citations }: { citations: Citation[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="bc-sources">
      <button type="button" className="bc-link-btn" aria-expanded={open}
              onClick={() => setOpen((o) => !o)}>
        {open ? TEXT.hideSources : TEXT.sources(citations.length)}
      </button>
      {open && (
        <ol>
          {citations.map((c, i) => (
            <li key={i}>
              <span className="bc-source-title">{c.document_title}</span>
              <span className={c.kind === "table" ? "bc-tag bc-tag-records" : "bc-tag bc-tag-policy"}>
                {sourceLabel(c.kind)}
              </span>
              {c.excerpt && <blockquote>{c.excerpt}</blockquote>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
