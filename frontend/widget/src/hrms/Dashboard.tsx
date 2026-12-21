// CubexHR Dashboard (spec 007 FR-005, FR-006): greeting card and today's attendance.
// Punch times live in HrmsApp state for this page load only.
import { useEffect, useState } from "react";
import { Avatar } from "./Shell";
import { CheckIcon, ClockIcon, FingerprintIcon, LaptopIcon, PhoneIcon } from "./icons";
import { SAMPLE, dayGreeting, displayName, formatDate, formatTime, minutesOf } from "./sample";

export type Punch = { inAt: Date | null; outAt: Date | null };

function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

function duration(mins: number): string {
  const m = Math.max(0, Math.floor(mins));
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export function Dashboard(props: { email: string; punch: Punch; onPunch: () => void }) {
  const now = useNow();
  const name = displayName(props.email);
  const { start, end, targetHours } = SAMPLE.shift;
  const nowMin = now.getHours() * 60 + now.getMinutes() + now.getSeconds() / 60;
  const startMin = minutesOf(start);
  const endMin = minutesOf(end);
  const progress = Math.min(1, Math.max(0, (nowMin - startMin) / (endMin - startMin)));

  let shiftLine: string;
  if (nowMin < startMin) shiftLine = `Shift starts in ${duration(startMin - nowMin)}`;
  else if (nowMin < endMin) shiftLine = `Shift in progress · ${duration(endMin - nowMin)} left`;
  else shiftLine = `Shift ended ${duration(nowMin - endMin)} ago`;

  const { inAt, outAt } = props.punch;
  const worked = inAt ? ((outAt ?? now).getTime() - inAt.getTime()) / 60000 : 0;
  const punchLabel = !inAt ? "Punch in" : !outAt ? "Punch out" : "Done for today";
  const punchHint = !inAt ? "Tap to start" : !outAt ? `In since ${formatTime(inAt)}` : `Out at ${formatTime(outAt)}`;
  const onTime = SAMPLE.lastDays.filter((d) => !d.late).length;

  return (
    <div className="hr-stack">
      <section className="hr-card hr-hero" aria-label="Greeting">
        <Avatar email={props.email} size="xl" online />
        <div className="hr-hero-text">
          <h2>{dayGreeting(now)}{name ? `, ${name}` : ""}!</h2>
          <p className="hr-hero-date">{formatDate(now, { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</p>
          <p className="hr-muted">{SAMPLE.employeeId} · {SAMPLE.designation} · {SAMPLE.department}</p>
        </div>
      </section>

      <section className="hr-card hr-attendance" aria-label="Today's attendance">
        <div className="hr-att-clock">
          <h3>Today, {formatDate(now, { weekday: "long", day: "numeric", month: "short" })}</h3>
          <p className="hr-clock" aria-live="off">
            {now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </p>
          <p className="hr-muted">
            Shift {start} to {end} · {inAt ? `Punched in at ${formatTime(inAt)}` : "Not punched in yet"}
          </p>
          <div className="hr-progress" role="progressbar" aria-label="Shift progress"
               aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)}>
            <span className="hr-progress-fill" style={{ width: `${progress * 100}%` }} />
            <span className="hr-progress-dot" style={{ left: `${progress * 100}%` }} />
          </div>
          <div className="hr-progress-legend">
            <span>{start}</span><span className="hr-strong">{shiftLine}</span><span>{end}</span>
          </div>
          <div className="hr-days-head">
            <p className="hr-label">Last 5 working days</p>
            <span className="hr-muted">{onTime} on time · {SAMPLE.lastDays.length - onTime} late</span>
          </div>
          <ul className="hr-days">
            {SAMPLE.lastDays.map((d) => (
              <li key={d.day}>
                <span className={`hr-day${d.late ? " hr-day-late" : ""}`} title={d.late ? "Late" : "On time"}>
                  {d.late ? <ClockIcon /> : <CheckIcon />}
                </span>
                {d.day}
              </li>
            ))}
          </ul>
        </div>

        <div className="hr-att-punch">
          <div className="hr-dial">
            <button type="button" className="hr-punch" onClick={props.onPunch} disabled={!!outAt}>
              <FingerprintIcon />
              <strong>{punchLabel}</strong>
              <span>{punchHint}</span>
            </button>
          </div>
          <p className="hr-muted hr-punch-from"><LaptopIcon /> Punching from <b>Web</b></p>
        </div>

        <div className="hr-att-side">
          <div className="hr-tiles">
            <div className="hr-tile">
              <span className="hr-muted">Punched in</span>
              <strong>{inAt ? formatTime(inAt) : "--:--"}</strong>
              <span className="hr-muted">{inAt ? "Web" : "Not yet"}</span>
            </div>
            <div className="hr-tile">
              <span className="hr-muted">Punched out</span>
              <strong>{outAt ? formatTime(outAt) : "--:--"}</strong>
              <span className="hr-muted">{outAt ? "Web" : "Not yet"}</span>
            </div>
            <div className="hr-tile">
              <span className="hr-muted">Worked today</span>
              <strong>{duration(worked)}</strong>
              <span className="hr-muted">Target {targetHours} h</span>
            </div>
          </div>
          <p className="hr-label">Punch sources</p>
          <div className="hr-chips">
            <span className="hr-chip hr-chip-on"><LaptopIcon /> Web · you</span>
            <span className="hr-chip"><PhoneIcon /> Mobile</span>
          </div>
        </div>
      </section>
    </div>
  );
}
