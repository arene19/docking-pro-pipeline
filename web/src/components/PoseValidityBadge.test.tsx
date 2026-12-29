/**
 * The pose-validity marks in the UI.
 *
 * The assertions here are deliberately about the three *distinguishable*
 * states rather than about styling: a failing pose must be named, a passing
 * pose must read as a quiet pass, and a pose with no verdict must read as
 * neither. Collapsing the third into the second is the bug this component
 * exists to prevent, so it gets its own test.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PoseValidityBadge, PoseValidityPanel } from "./PoseValidityBadge";
import { POSE_INVALID_MARKER, poseValidityOf, summarizePoseValidity } from "../poseValidity";

const FAILING = {
  Ligand_ID: "bad",
  Pose_Validity_Checks: "pose_parsed=pass;internal_clash=fail;receptor_clash=pass",
  Pose_Strain_kcal_mol: 41.7,
};
const PASSING = {
  Ligand_ID: "good",
  Pose_Validity_Checks: "pose_parsed=pass;internal_clash=pass;receptor_clash=pass",
  Pose_Strain_kcal_mol: 6.2,
};
const UNCHECKED = { Ligand_ID: "unknown" };

describe("PoseValidityBadge", () => {
  it("names a failing pose", () => {
    render(<PoseValidityBadge row={FAILING} />);
    expect(screen.getByText(POSE_INVALID_MARKER)).toBeTruthy();
  });

  it("marks a passing pose quietly", () => {
    render(<PoseValidityBadge row={PASSING} />);
    expect(screen.getByText("Pose OK")).toBeTruthy();
    expect(screen.queryByText(POSE_INVALID_MARKER)).toBeNull();
  });

  it("says a pose was not checked rather than implying it passed", () => {
    render(<PoseValidityBadge row={UNCHECKED} />);
    expect(screen.getByText("Pose not checked")).toBeTruthy();
    expect(screen.queryByText("Pose OK")).toBeNull();
    expect(screen.queryByText(POSE_INVALID_MARKER)).toBeNull();
  });
});

describe("PoseValidityPanel", () => {
  it("lists the failed checks by name", () => {
    render(<PoseValidityPanel row={FAILING} />);
    expect(screen.getByRole("alert").textContent).toContain("no internal steric clash");
  });

  /**
   * Same hazard as the Results card: the bullets under the marker are the
   * checks this pose FAILED, worded as what each check verifies. The marker
   * above them is a verdict on the pose, not on the list, so the list needs
   * its own verdict word — asserted on the list item itself, since the block
   * read plausibly either way.
   */
  it("prints a failed check as a failure, not as a statement about the pose", () => {
    render(<PoseValidityPanel row={FAILING} />);
    const block = screen.getByRole("alert").textContent ?? "";
    expect(block).toContain("Failed checks:");
    expect(block.indexOf("Failed checks:")).toBeLessThan(block.indexOf("no internal steric clash"));
  });

  it("names the checks that did not run, so the gap is visible", () => {
    render(
      <PoseValidityPanel
        row={{ Pose_Validity_Checks: "pose_parsed=pass;internal_clash=pass;receptor_clash=skip" }}
      />,
    );
    expect(screen.getByText(/Not checked: no steric clash with the receptor/)).toBeTruthy();
  });

  it("captions strain as a heuristic", () => {
    const { container } = render(<PoseValidityPanel row={PASSING} />);
    expect(container.textContent).toContain("Torsional strain (heuristic): 6.20 kcal/mol");
  });

  it("shows no strain line when there is no strain value", () => {
    const { container } = render(<PoseValidityPanel row={{ ...PASSING, Pose_Strain_kcal_mol: "" }} />);
    expect(container.textContent).not.toContain("Torsional strain");
  });
});

describe("poseValidityOf", () => {
  it("returns null for a row with no pose-validity data", () => {
    expect(poseValidityOf(UNCHECKED)).toBeNull();
  });

  it("returns null when every check was skipped", () => {
    expect(poseValidityOf({ Pose_Validity_Checks: "internal_clash=skip" })).toBeNull();
  });

  it("ignores check names it does not know", () => {
    expect(poseValidityOf({ Pose_Validity_Checks: "not_a_check=fail" })).toBeNull();
  });

  it("reports the failures in report order", () => {
    const state = poseValidityOf({
      Pose_Validity_Checks: "inside_grid_box=fail;bond_lengths=fail",
    });
    expect(state?.failures).toEqual(["bond_lengths", "inside_grid_box"]);
  });
});

describe("summarizePoseValidity", () => {
  it("counts passing, failing and unchecked separately", () => {
    const summary = summarizePoseValidity([FAILING, PASSING, PASSING, UNCHECKED]);
    expect(summary).toEqual({ checked: 3, failing: 1, passing: 2, unchecked: 1 });
  });
});
