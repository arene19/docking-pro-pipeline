/**
 * The run-level sentence on the Results overview.
 *
 * "3 of 50 top poses fail physical validity" is the whole point, so the first
 * test asserts that exact shape of sentence. The rest guard the two ways this
 * card could mislead: going silent on a clean run (leaving a reader unable to
 * tell "all fine" from "nothing checked"), and counting an unchecked row as a
 * pass.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PoseValiditySummaryCard } from "./PoseValiditySummaryCard";

function rows(passing: number, failing: number, unchecked = 0): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  for (let i = 0; i < passing; i += 1) {
    out.push({
      Ligand_ID: `ok_${i}`,
      Target: "T1",
      Pose_Validity_Checks: "pose_parsed=pass;internal_clash=pass",
    });
  }
  for (let i = 0; i < failing; i += 1) {
    out.push({
      Ligand_ID: `bad_${i}`,
      Target: "T1",
      Pose_Validity_Checks: "pose_parsed=pass;internal_clash=fail",
    });
  }
  for (let i = 0; i < unchecked; i += 1) {
    out.push({ Ligand_ID: `unknown_${i}`, Target: "T1" });
  }
  return out;
}

describe("PoseValiditySummaryCard", () => {
  it("states how many of the top poses fail", () => {
    render(<PoseValiditySummaryCard rows={rows(47, 3)} />);
    expect(
      screen.getByText(/3 of 50 top poses fail physical validity/),
    ).toBeTruthy();
  });

  it("names the failing compounds and the checks they failed", () => {
    const { container } = render(<PoseValiditySummaryCard rows={rows(1, 1)} />);
    expect(container.textContent).toContain("bad_0");
    expect(container.textContent).toContain("no internal steric clash");
  });

  /**
   * The check labels are positive statements of what each check verifies, so
   * printing one with no verdict word in front of it hands the reader a
   * failure worded as a pass: "bad_0 @ T1 — no internal steric clash" is the
   * list of what this pose FAILED. The whole rendered line is asserted, not a
   * substring of it, because the substring is what read correctly all along.
   */
  it("prints a failed check as a failure, not as a statement about the pose", () => {
    render(<PoseValiditySummaryCard rows={rows(0, 1)} />);
    expect(screen.getByRole("listitem").textContent).toBe(
      "bad_0 @ T1 — Failed: no internal steric clash",
    );
  });

  it("says so on a clean run rather than going silent", () => {
    const { container } = render(<PoseValiditySummaryCard rows={rows(12, 0)} />);
    expect(container.textContent).toContain(
      "All 12 top poses pass the physical-validity checks",
    );
  });

  it("counts unchecked rows apart from passing ones", () => {
    const { container } = render(<PoseValiditySummaryCard rows={rows(4, 0, 2)} />);
    expect(container.textContent).toContain("All 4 top poses pass");
    expect(container.textContent).toContain("2 row(s) have no verdict");
    expect(container.textContent).toContain("That is not a pass");
  });

  it("renders nothing when no row was ever checked", () => {
    const { container } = render(<PoseValiditySummaryCard rows={rows(0, 0, 5)} />);
    expect(container.textContent).toContain("no verdict");
  });

  it("renders nothing at all without rows", () => {
    const { container } = render(<PoseValiditySummaryCard rows={[]} />);
    expect(container.innerHTML).toBe("");
  });

  it("offers to show the failing poses when the caller can act on it", async () => {
    const onShowFailing = vi.fn();
    render(<PoseValiditySummaryCard rows={rows(2, 1)} onShowFailing={onShowFailing} />);
    await userEvent.click(screen.getByRole("button", { name: /Show only failing poses/ }));
    expect(onShowFailing).toHaveBeenCalledOnce();
  });

  it("offers no jump on a clean run", () => {
    render(<PoseValiditySummaryCard rows={rows(3, 0)} onShowFailing={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /Show only failing poses/ })).toBeNull();
  });
});
