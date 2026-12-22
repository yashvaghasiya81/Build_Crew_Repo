// The moving part of the sign-in page (spec 011 FR-007, FR-022): sample document pages take turns
// at the front, the line that answers is highlighted, and the answer comes out beside it.
// Sample text only, nothing here comes from the company's own documents.

import { useEffect, useState } from "react";
import { PRODUCT_NAME } from "./brand";
import { DocIcon } from "./icons";

const SAMPLES = [
  { question: "How much annual leave do I get?", title: "Leave policy", file: "leave-policy.pdf",
    answer: "You get 20 working days of paid leave each year." },
  { question: "What is the travel refund limit?", title: "Travel policy", file: "travel-policy.pdf",
    answer: "Trips cancelled 7 days ahead are refunded in full." },
  { question: "Who approves a new laptop?", title: "IT guide", file: "it-guide.pdf",
    answer: "Your team lead approves it, then IT orders it." },
];
const EVERY_MS = 5200;
const PLACE = ["front", "right", "left"];
const stillMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Grey lines standing for text, as widths in percent. */
const Lines = ({ widths }: { widths: number[] }) => (
  <>{widths.map((w, i) => <i key={i} style={{ width: `${w}%` }} />)}</>
);

export function Showcase() {
  const [shown, setShown] = useState(0);
  // Turns by itself until someone picks a question, points at it or moves focus into it.
  const [auto, setAuto] = useState(() => !stillMotion());
  const [held, setHeld] = useState(false);

  useEffect(() => {
    if (!auto || held) return;
    const timer = window.setInterval(() => setShown((n) => (n + 1) % SAMPLES.length), EVERY_MS);
    return () => window.clearInterval(timer);
  }, [auto, held]);

  const pick = (i: number) => {
    setAuto(false);
    setShown(i);
  };
  const current = SAMPLES[shown];

  return (
    <aside className="showcase" aria-label={`About ${PRODUCT_NAME}`}>
      <div className="showcase-copy">
        <h2>Answers to your work questions, with the source behind them</h2>
        <p>Only from documents you're allowed to see.</p>
      </div>

      <div className="showcase-stage" onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}>
        {SAMPLES.map((s, i) => (
          <div key={s.file} className={`sheet sheet-${PLACE[(i - shown + SAMPLES.length) % SAMPLES.length]}`}
               aria-hidden="true" onClick={() => pick(i)}>
            <strong>{s.title}</strong>
            <small>{s.file}</small>
            <Lines widths={[100, 92, 97, 58]} />
            <p><mark>{s.answer}</mark></p>
            <Lines widths={[96, 100, 88, 94, 40]} />
          </div>
        ))}
        <div key={shown} className="showcase-answer">
          <p>{current.answer}</p>
          <span><DocIcon /> {current.title}</span>
        </div>
      </div>

      <div className="showcase-questions" role="group" aria-label="Example questions"
           onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
        {SAMPLES.map((s, i) => (
          <button key={s.file} type="button" aria-pressed={i === shown} onClick={() => pick(i)}>
            {s.question}
          </button>
        ))}
      </div>
    </aside>
  );
}
