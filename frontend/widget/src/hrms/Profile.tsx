// CubexHR My profile (spec 012 FR-007): ID card, Details and Projects. Name and work email
// come from the signed-in account; every other value is sample content (FR-009).
import { Avatar } from "./Shell";
import { SAMPLE, displayName } from "./sample";

export function Profile({ email }: { email: string }) {
  const name = displayName(email) ?? email.split("@")[0];
  const details: [string, string][] = [
    ["Full name", name],
    ["Employee ID", SAMPLE.employeeId],
    ["Work email", email],
    ["Phone", SAMPLE.phone],
    ["Department", SAMPLE.department],
    ["Designation", SAMPLE.designation],
    ["Role", SAMPLE.role],
    ["Employment type", SAMPLE.type],
    ["Joining date", SAMPLE.joined],
    ["Stage", SAMPLE.stage],
    ["Date of birth", SAMPLE.dob],
    ["Reporting manager", SAMPLE.manager],
  ];

  return (
    <div className="hr-profile">
      <div className="hr-idcard-wrap">
        <span className="hr-lanyard" aria-hidden="true" />
        <section className="hr-idcard" aria-label="Employee card">
          <span className="hr-idcard-slot" aria-hidden="true" />
          <Avatar email={email} size="xl" />
          <h2>{name}</h2>
          <p className="hr-idcard-role">{SAMPLE.designation}</p>
          <dl className="hr-idcard-grid">
            <div><dt>Department</dt><dd>{SAMPLE.department}</dd></div>
            <div><dt>Employee ID</dt><dd>{SAMPLE.employeeId}</dd></div>
            <div><dt>Joined</dt><dd>{SAMPLE.joinedShort}</dd></div>
            <div><dt>Type</dt><dd>{SAMPLE.type}</dd></div>
            <div className="hr-idcard-wide"><dt>Phone</dt><dd>{SAMPLE.phone}</dd></div>
          </dl>
        </section>
      </div>

      <div className="hr-stack">
        <section className="hr-card" aria-labelledby="hr-details-title">
          <h2 id="hr-details-title" className="hr-card-title">Details</h2>
          <p className="hr-muted">As entered by HR.</p>
          <dl className="hr-details">
            {details.map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
            ))}
          </dl>
        </section>

        <section className="hr-card" aria-labelledby="hr-projects-title">
          <h2 id="hr-projects-title" className="hr-card-title">Projects</h2>
          <p className="hr-muted">Active projects led or joined.</p>
          <ul className="hr-projects">
            {SAMPLE.projects.map((p) => (
              <li key={p.name}>
                <span className="hr-project-mark" aria-hidden="true">{p.name.charAt(0)}</span>
                <span className="hr-project-text"><strong>{p.name}</strong><span className="hr-muted">{p.role}</span></span>
                <span className={`hr-status${p.status === "Active" ? " hr-status-on" : ""}`}>{p.status}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
