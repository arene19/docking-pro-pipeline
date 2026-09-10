import type { RunNotes } from "../api";

type Props = {
  notes: RunNotes;
  title?: string;
};

export function RunNotesPanel({ notes, title = "Run notes" }: Props) {
  const hasCaveats = notes.caveat_lines.length > 0 || notes.warnings.length > 0;
  const hasPrep = notes.receptor_prep.length > 0;

  return (
    <div className="card run-notes">
      <h3>
        {title} <code>{notes.run_id}</code>
      </h3>
      {notes.env_fallback && (
        <div className="warn-banner">
          Unauthenticated env fallback — this run&apos;s user came from{" "}
          <code>DOCKING_PRO_USER</code>, not a signed-in SSO identity.
        </div>
      )}
      {hasCaveats ? (
        <>
          <p className="muted" style={{ marginTop: 0 }}>
            Warnings recorded during this run (including flexible→rigid fallback per receptor).
          </p>
          <ul className="run-notes-list">
            {(notes.caveat_lines.length ? notes.caveat_lines : notes.warnings).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      ) : (
        <p className="muted" style={{ marginTop: 0 }}>
          No warnings recorded for this run.
        </p>
      )}
      {hasPrep ? (
        <>
          <strong>Receptor prep (this run)</strong>
          <ul className="prep-list">
            {notes.receptor_prep.map((r) => (
              <li key={r.target}>
                <span className={`prep-badge ${r.level}`}>{r.label}</span> {r.target} — {r.blurb}
                {r.heterogens_stripped?.length > 0 && (
                  <div className="warn-text">
                    Cofactors/metals removed: {r.heterogens_stripped.join(", ")}
                  </div>
                )}
                {r.cofactor_conflict && (
                  <div className="error-text">
                    Cofactor conflict — require_cofactors is enabled but heterogens were stripped.
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="muted">No receptor-prep details stored on this run&apos;s manifest.</p>
      )}
    </div>
  );
}
