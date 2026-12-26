/**
 * The figure that makes the bias visible.
 *
 * A chemist is meant to *see* that their top hits are the big ones, so these
 * assertions are about what reaches the screen: a point per compound, the
 * correlation, and the note offering the efficiency sort.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ScoreSizeBiasCard } from "./ScoreSizeBiasCard";

function ladder(): Record<string, unknown>[] {
  const rows: Record<string, unknown>[] = [];
  for (let heavy = 10; heavy <= 40; heavy += 3) {
    rows.push({
      Ligand_ID: `lig_${heavy}`,
      Target: "T",
      Scoring_Engine: "vina",
      Heavy_Atom_Count: heavy,
      Docking_Score_kcal_mol: -(4 + 0.22 * heavy),
    });
  }
  return rows;
}

describe("ScoreSizeBiasCard", () => {
  it("plots one point per scored compound", () => {
    const { container } = render(<ScoreSizeBiasCard rows={ladder()} />);
    expect(container.querySelectorAll("circle")).toHaveLength(11);
    expect(container.querySelector("path")).toBeTruthy(); // the fitted trend
  });

  it("reports the correlation for the run", () => {
    render(<ScoreSizeBiasCard rows={ladder()} />);
    expect(screen.getByTestId("size-bias-r").textContent).toBe("-1.00");
  });

  it("recommends an efficiency sort when the bias is strong, and acts on it", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    render(<ScoreSizeBiasCard rows={ladder()} onSortByEfficiency={onSort} />);
    expect(screen.getByTestId("size-bias-note")).toHaveTextContent(
      /Docking score tracks molecular size/,
    );
    await user.click(screen.getByRole("button", { name: /Sort the hit table/ }));
    expect(onSort).toHaveBeenCalledTimes(1);
  });

  it("says what is missing rather than drawing an empty chart", () => {
    render(<ScoreSizeBiasCard rows={[]} />);
    expect(screen.getByText(/No scored rows with a heavy-atom count yet/)).toBeInTheDocument();
  });

  it("does not claim a bias it has not measured", () => {
    const flat = [10, 20, 30, 40].map((heavy, i) => ({
      Ligand_ID: `l${i}`,
      Scoring_Engine: "vina",
      Heavy_Atom_Count: heavy,
      Docking_Score_kcal_mol: -7.5,
    }));
    render(<ScoreSizeBiasCard rows={flat} />);
    expect(screen.queryByTestId("size-bias-note")).toBeNull();
    expect(screen.getByTestId("size-bias-r").textContent).toBe("n/a");
  });
});
