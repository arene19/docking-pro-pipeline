/**
 * Reading the pose-validity columns in the browser.
 *
 * Mirrored by hand from `src/docking_pro/pipeline/pose_validity.py` — that
 * module is the source of truth for the check names, the marker text and the
 * encoding; this file only carries what the UI needs to read a results row.
 * `tests/test_pose_validity.py` asserts the two stay in sync, so a new check
 * fails the Python suite until it is added here.
 *
 * The one rule worth restating here, because it is easy to get wrong in a
 * component: a row with no pose-validity data is **unchecked**, not valid.
 * `poseValidityOf` returns `null` for it, and a `null` must never be rendered
 * the way a pass is.
 */

/** Check name -> short human label, in report order. */
export const POSE_CHECK_LABELS: Record<string, string> = {
  pose_parsed: "pose readable and matches the docked ligand",
  bond_lengths: "bond lengths within tolerance",
  bond_angles: "bond angles within tolerance",
  internal_clash: "no internal steric clash",
  aromatic_ring_flatness: "aromatic rings planar",
  non_aromatic_ring_puckering: "saturated rings not flattened",
  double_bond_flatness: "double bonds planar",
  stereochemistry: "stereochemistry preserved from input",
  receptor_clash: "no steric clash with the receptor",
  inside_grid_box: "ligand inside the search box",
};

export const POSE_CHECK_NAMES: string[] = Object.keys(POSE_CHECK_LABELS);

export const POSE_INVALID_MARKER = "PHYSICALLY IMPLAUSIBLE POSE";

export const POSE_INVALID_EXPLANATION =
  "This pose failed one or more physical-validity checks (geometry, steric clash, stereochemistry or search-box containment). It is shown, not hidden, so the failure can be inspected — but it should not be presented as a binding mode.";

export const POSE_STRAIN_CAPTION =
  "Pose_Strain_kcal_mol is a HEURISTIC force-field estimate, not a measurement: the MMFF94s (or UFF) energy of the docked conformer minus the energy of the same conformer after local relaxation. It is a lower bound on true torsional strain (the relaxed reference is the nearest local minimum, not the global one), it is not comparable between ligands of different size, and it is deliberately NOT part of the Pose_Valid verdict. High strain is a reason to look at a pose, not a reason to reject it.";

export const POSE_VALIDITY_CHECKS_COLUMN = "Pose_Validity_Checks";

/** One row's pose-validity state, as the UI needs it. */
export interface PoseValidityState {
  /** `false` when a check failed, `true` when every check that ran passed. */
  valid: boolean;
  /** Failed check names, in report order. */
  failures: string[];
  /** Checks that could not be run, in report order. */
  skipped: string[];
}

function decodeChecks(value: unknown): Record<string, boolean | null> {
  if (value == null) return {};
  const text = String(value).trim();
  if (!text || text.toLowerCase() === "nan") return {};
  const checks: Record<string, boolean | null> = {};
  for (const token of text.split(";")) {
    const [rawName, rawState] = token.split("=");
    if (rawState === undefined) continue;
    const name = rawName.trim();
    const state = rawState.trim().toLowerCase();
    if (!(name in POSE_CHECK_LABELS)) continue;
    if (state === "pass") checks[name] = true;
    else if (state === "fail") checks[name] = false;
    else if (state === "skip") checks[name] = null;
  }
  return checks;
}

/**
 * The row's pose-validity state, or `null` when the pose was not checked.
 *
 * `null` covers a results row from before this feature existed, a ligand with
 * no input SMILES to read bond orders from, and a pose file that was not there
 * — all of which mean "nothing is known", which is a different thing from
 * "fine" and must not be drawn like it.
 */
export function poseValidityOf(row: Record<string, unknown>): PoseValidityState | null {
  const checks = decodeChecks(row[POSE_VALIDITY_CHECKS_COLUMN]);
  const names = Object.keys(checks);
  if (!names.length) return null;
  const failures = POSE_CHECK_NAMES.filter((n) => checks[n] === false);
  const skipped = POSE_CHECK_NAMES.filter((n) => n in checks && checks[n] === null);
  if (!failures.length && !POSE_CHECK_NAMES.some((n) => checks[n] === true)) return null;
  return { valid: failures.length === 0, failures, skipped };
}

/** Human labels for a list of check names. */
export function poseFailureLabels(failures: string[]): string[] {
  return failures.map((name) => POSE_CHECK_LABELS[name] ?? name);
}

/** Run-level counts over a set of result rows. */
export interface PoseValiditySummary {
  checked: number;
  failing: number;
  passing: number;
  unchecked: number;
}

export function summarizePoseValidity(rows: Record<string, unknown>[]): PoseValiditySummary {
  let checked = 0;
  let failing = 0;
  let unchecked = 0;
  for (const row of rows) {
    const state = poseValidityOf(row);
    if (!state) {
      unchecked += 1;
      continue;
    }
    checked += 1;
    if (!state.valid) failing += 1;
  }
  return { checked, failing, passing: checked - failing, unchecked };
}

/**
 * The run-level sentence for the Results overview, or `null` when nothing was
 * checked. Kept in step with `PoseValiditySummary.sentence()` in Python so the
 * screen and the PDF say the same thing.
 */
export function poseValiditySentence(summary: PoseValiditySummary): string | null {
  if (summary.checked === 0) return null;
  if (summary.failing === 0) {
    return `All ${summary.checked} top poses pass the physical-validity checks (geometry, steric clash, stereochemistry, search-box containment).`;
  }
  return `${summary.failing} of ${summary.checked} top poses fail physical validity. Failing poses are marked, not removed — check them before using any of them as a binding mode.`;
}
