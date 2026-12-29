/**
 * Pose-validity badges: the mark a failing pose carries in the UI.
 *
 * Its own component rather than a change to `HitsTable.tsx`, so this and the
 * scaffold-diversity work do not edit the same file.
 *
 * Three states, drawn three different ways on purpose:
 *
 * - **failed** — red, named, with the failed checks listed. The pose is still
 *   shown; the badge is what stops it being read as a binding mode.
 * - **passed** — a quiet green tick. Deliberately understated: passing the
 *   geometry checks is the floor, not a result, and a physically valid pose can
 *   still be the wrong pose.
 * - **unchecked** — grey, and says so. An unchecked pose must never look like a
 *   passing one, which is the whole reason this component does not simply
 *   render nothing when there is no verdict.
 */

import { Tip } from "../Tip";
import {
  POSE_INVALID_EXPLANATION,
  POSE_INVALID_MARKER,
  POSE_STRAIN_CAPTION,
  poseFailureLabels,
  poseValidityOf,
  type PoseValidityState,
} from "../poseValidity";

function strainOf(row: Record<string, unknown>): number | null {
  const raw = row.Pose_Strain_kcal_mol;
  if (raw == null || raw === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/** The compact inline badge, for a table cell or a drawer header. */
export function PoseValidityBadge({
  row,
  showUnchecked = true,
}: {
  row: Record<string, unknown>;
  /** Draw the grey "not checked" badge. Off only where space forbids it. */
  showUnchecked?: boolean;
}) {
  const state = poseValidityOf(row);

  if (!state) {
    if (!showUnchecked) return null;
    return (
      <span
        className="badge"
        style={{ background: "#eceff1", color: "#546e7a", whiteSpace: "nowrap" }}
      >
        Pose not checked
        <Tip text="No physical-validity verdict for this pose. That is not a pass: nothing is known about whether this geometry is possible. It happens for results produced before pose checking existed, for a ligand with no input SMILES to read bond orders from, and when the pose file could not be read." />
      </span>
    );
  }

  if (!state.valid) {
    return (
      <span
        className="badge"
        style={{ background: "#fdecea", color: "#b3261e", fontWeight: 600, whiteSpace: "nowrap" }}
      >
        {POSE_INVALID_MARKER}
        <Tip
          text={`Failed: ${poseFailureLabels(state.failures).join("; ")}. ${POSE_INVALID_EXPLANATION}`}
        />
      </span>
    );
  }

  return (
    <span className="badge" style={{ background: "#e8f5e9", color: "#2e7d32", whiteSpace: "nowrap" }}>
      Pose OK
      <Tip text="This pose passed the physical-validity checks: ligand geometry, internal and receptor steric clash, stereochemistry against the input SMILES, and containment in the search box. A physically valid pose can still be the wrong pose — these checks say the geometry is possible, not that the binding mode is right." />
    </span>
  );
}

/** The full panel, for the ligand detail drawer: badge, checks, strain. */
export function PoseValidityPanel({ row }: { row: Record<string, unknown> }) {
  const state: PoseValidityState | null = poseValidityOf(row);
  const strain = strainOf(row);

  return (
    <div style={{ marginTop: "0.75rem" }}>
      <PoseValidityBadge row={row} />
      {state && !state.valid && (
        <div
          className="error"
          style={{ marginTop: "0.5rem" }}
          role="alert"
        >
          <strong>{POSE_INVALID_MARKER}</strong>
          {/* The marker is a verdict on the pose; the list needs its own, or
              each label reads as something the pose satisfies. */}
          <p style={{ margin: "0.35rem 0 0" }}>Failed checks:</p>
          <ul style={{ margin: "0.35rem 0 0.35rem 1.1rem" }}>
            {poseFailureLabels(state.failures).map((label) => (
              <li key={label}>{label}</li>
            ))}
          </ul>
          <span className="muted">{POSE_INVALID_EXPLANATION}</span>
        </div>
      )}
      {state && state.skipped.length > 0 && (
        <p className="muted" style={{ marginTop: "0.35rem" }}>
          Not checked: {poseFailureLabels(state.skipped).join("; ")}. Those checks did not run,
          so nothing is known about them either way.
        </p>
      )}
      {strain != null && (
        <p className="muted" style={{ marginTop: "0.35rem" }}>
          Torsional strain (heuristic): {strain.toFixed(2)} kcal/mol
          <Tip text={POSE_STRAIN_CAPTION} />
        </p>
      )}
    </div>
  );
}
