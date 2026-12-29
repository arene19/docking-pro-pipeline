/**
 * Run-level pose validity, on the Results overview.
 *
 * "3 of 50 top poses fail physical validity" is the sentence a chemist needs
 * before they open the hits table, not after they have already exported a
 * figure. Its own component, so neither `HitsTable.tsx` nor
 * `ResultsOverviewPanel.tsx` has to grow a second concern.
 *
 * It renders a clean run too. A card that appears only on a bad run would make
 * its absence ambiguous — did everything pass, or did nothing get checked? —
 * and those are exactly the two states this feature exists to tell apart.
 */

import { useMemo } from "react";
import { Tip } from "../Tip";
import {
  POSE_INVALID_EXPLANATION,
  poseFailureLabels,
  poseValidityOf,
  poseValiditySentence,
  summarizePoseValidity,
} from "../poseValidity";

const MAX_LISTED = 12;

export function PoseValiditySummaryCard({
  rows,
  onShowFailing,
}: {
  rows: Record<string, unknown>[];
  /** Offered only where the caller can act on it (the hits table). */
  onShowFailing?: () => void;
}) {
  const summary = useMemo(() => summarizePoseValidity(rows), [rows]);
  const failing = useMemo(
    () =>
      rows
        .map((row) => ({ row, state: poseValidityOf(row) }))
        .filter((entry) => entry.state && !entry.state.valid)
        .map((entry) => ({
          ligand: String(entry.row.Ligand_ID ?? entry.row.ligand_name ?? "—"),
          target: String(entry.row.Target ?? entry.row.target ?? ""),
          failures: poseFailureLabels(entry.state!.failures),
        })),
    [rows],
  );

  if (!rows.length) return null;

  const sentence = poseValiditySentence(summary);
  if (!sentence && !summary.unchecked) return null;

  return (
    <div className="card">
      <h3>
        Pose physical validity{" "}
        <Tip text="Whether each top-ranked pose is geometrically possible: ligand bond lengths and angles, aromatic ring planarity, internal and receptor steric clash (metal coordination is not counted as a clash), stereochemistry against the input SMILES, and containment in the search box. Checked with PoseBusters plus the app's own receptor, box and stereochemistry checks. A physically valid pose can still be the wrong pose." />
      </h3>

      {sentence && (
        <p
          style={{ margin: 0, fontWeight: summary.failing > 0 ? 600 : 400 }}
          className={summary.failing > 0 ? "error" : undefined}
        >
          {sentence}
        </p>
      )}

      {summary.unchecked > 0 && (
        <p className="muted" style={{ marginTop: "0.4rem" }}>
          {summary.unchecked} row(s) have no verdict. That is not a pass — nothing is known about
          whether those poses are physically possible.
        </p>
      )}

      {failing.length > 0 && (
        <>
          <ul style={{ margin: "0.6rem 0 0.4rem 1.1rem" }}>
            {failing.slice(0, MAX_LISTED).map((entry) => (
              <li key={`${entry.ligand}@@${entry.target}`}>
                <strong>{entry.ligand}</strong>
                {entry.target ? ` @ ${entry.target}` : ""} — Failed: {entry.failures.join("; ")}
              </li>
            ))}
          </ul>
          {failing.length > MAX_LISTED && (
            <p className="muted" style={{ margin: 0 }}>
              … and {failing.length - MAX_LISTED} more.
            </p>
          )}
          <p className="muted" style={{ marginTop: "0.4rem" }}>
            {POSE_INVALID_EXPLANATION}
          </p>
          {onShowFailing && (
            <button type="button" className="secondary" onClick={onShowFailing}>
              Show only failing poses in the hits table
            </button>
          )}
        </>
      )}
    </div>
  );
}
