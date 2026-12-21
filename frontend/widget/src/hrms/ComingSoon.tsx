// Placeholder for CubexHR sections that aren't built yet (spec 007 FR-008).
export function ComingSoon({ label, onHome }: { label: string; onHome: () => void }) {
  return (
    <section className="hr-card hr-soon">
      <h2>{label} is coming soon</h2>
      <p className="hr-muted">This part of CubexHR isn't available yet. Meanwhile, the assistant in the
        corner can answer questions about policies and your own records.</p>
      <button type="button" className="hr-btn-ghost" onClick={onHome}>Back to dashboard</button>
    </section>
  );
}
