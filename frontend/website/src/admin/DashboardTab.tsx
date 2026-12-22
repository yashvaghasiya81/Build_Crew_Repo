// Admin → Dashboard (spec 023): one company's usage and speed. Counts and times only; the server
// decides which company, from the signed-in admin.
import { useEffect, useState } from "react";
import { Dashboard, adminApi } from "./adminApi";

type Props = { token: string; guard: (action: () => Promise<unknown>) => Promise<boolean> };
const PERIODS = [{ days: 1, label: "Last 24 hours" }, { days: 7, label: "Last 7 days" }, { days: 30, label: "Last 30 days" }, { days: 90, label: "Last 90 days" }];

const share = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "—");
const seconds = (ms: number | null) => (ms === null ? "—" : `${(ms / 1000).toFixed(1)} s`);

export function DashboardTab({ token, guard }: Props) {
  const [period, setPeriod] = useState(30);
  const [data, setData] = useState<Dashboard | null>(null);
  useEffect(() => {
    let current = true; // a slow reply for the previous period must not replace the new one
    guard(async () => { const d = await adminApi.dashboard(token, period); if (current) setData(d); });
    return () => { current = false; };
  }, [guard, token, period]);

  if (!data) return <p className="muted" role="status">Loading…</p>;
  const max = Math.max(1, ...data.days.map((d) => d.questions));
  return (
    <section className="dash">
      <form className="admin-form">
        <select aria-label="Period" value={period} onChange={(e) => setPeriod(Number(e.target.value))}>
          {PERIODS.map((p) => <option key={p.days} value={p.days}>{p.label}</option>)}
        </select>
      </form>

      <h2>Usage</h2>
      <Tiles items={[
        ["Questions", String(data.questions)],
        ["People who asked", String(data.people)],
        ["Answered", share(data.answered, data.questions), `${data.answered} questions`],
        ["No answer found", share(data.no_answer, data.questions), `${data.no_answer} questions`],
        ["Refused", share(data.refused, data.questions), `${data.refused} questions`],
      ]} />

      <h2>Performance</h2>
      <Tiles items={[
        ["Average answer time", seconds(data.average_ms)],
        ["Typical answer time", seconds(data.typical_ms), "Half were faster"],
        ["Slow answer time", seconds(data.slow_ms), "95 of 100 were faster"],
        ["Failed", share(data.failed, data.questions), `${data.failed} questions`],
        ["From saved answers", share(data.cached, data.questions), `${data.cached} questions`],
      ]} />

      <h2>Where answers came from</h2>
      <Sources data={data} />

      <h2>Day by day</h2>
      <p className="usage-key" aria-hidden="true"><span><i /> Answered</span><span><i className="other" /> Not answered</span></p>
      <div className="admin-table-wrap"><table className="admin-table dash-days">
        <thead><tr><th>Day (UTC)</th><th>Questions</th><th aria-hidden="true" /><th>People</th><th>Answered</th><th>No answer</th><th>Refused</th><th>Failed</th><th>Typical time</th></tr></thead>
        <tbody>
          {[...data.days].reverse().map((d) => (
            <tr key={d.day} title={`${d.day}: ${d.answered} of ${d.questions} answered`}>
              <td>{d.day}</td>
              <td className="num">{d.questions}</td>
              <td aria-hidden="true">
                <span className="usage-bar">
                  {d.answered > 0 && <i style={{ width: `${(d.answered / max) * 100}%` }} />}
                  {d.questions > d.answered && <i className="other" style={{ width: `${((d.questions - d.answered) / max) * 100}%` }} />}
                </span>
              </td>
              <td className="num">{d.people}</td>
              <td className="num">{d.answered}</td>
              <td className="num">{d.no_answer}</td>
              <td className="num">{d.refused}</td>
              <td className="num">{d.failed}</td>
              <td className="num">{seconds(d.typical_ms)}</td>
            </tr>
          ))}
          {data.days.length === 0 && <tr><td colSpan={9} className="muted">No questions in this period.</td></tr>}
        </tbody>
      </table></div>
      <p className="muted dash-note">Counts and times only. It never shows who asked or what they asked.</p>
    </section>
  );
}

function Tiles({ items }: { items: [string, string, string?][] }) {
  return (
    <dl className="dash-tiles">
      {items.map(([label, value, note]) => (
        <div key={label}><dt>{label}</dt><dd>{value}</dd>{note && <dd className="note">{note}</dd>}</div>
      ))}
    </dl>
  );
}

function Sources({ data }: { data: Dashboard }) {
  const rows: [string, number][] = [["Documents", data.documents], ["Own records, such as leave", data.records], ["Both together", data.both]];
  const total = data.documents + data.records + data.both;
  if (!total) return <p className="muted">No answers in this period.</p>;
  return (
    <ul className="dash-sources">
      {rows.map(([label, count]) => (
        <li key={label}>
          <span>{label}</span>
          <span className="dash-track" aria-hidden="true"><i style={{ width: `${(count / total) * 100}%` }} /></span>
          <span className="num">{count} ({share(count, total)})</span>
        </li>
      ))}
    </ul>
  );
}
