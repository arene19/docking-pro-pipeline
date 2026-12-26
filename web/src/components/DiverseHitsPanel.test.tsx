/**
 * The diverse top-N control on the Hits tab.
 *
 * What matters here is that the control reports what the table is showing and
 * that changing it hands the page a new view rather than re-ranking anything
 * itself — and that the grouped list names the chemotypes a chemist is
 * choosing between.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DiverseHitsPanel } from "./DiverseHitsPanel";
import { CLUSTER_ID_COLUMN, SCAFFOLD_COLUMN, TANIMOTO_REFERENCE_COLUMN } from "../diversity";
import type { DiversityView } from "../diversity";

const ANALOGUE_SCAFFOLD = "O=C1CN=C(c2ccccc2)c2ccccc2N1";

function rows(): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  for (let i = 0; i < 12; i++) {
    out.push({
      Ligand_ID: `analogue_${i}`,
      Docking_Score_kcal_mol: -11 + i * 0.1,
      [SCAFFOLD_COLUMN]: ANALOGUE_SCAFFOLD,
      [CLUSTER_ID_COLUMN]: 1,
      [TANIMOTO_REFERENCE_COLUMN]: 0.82,
    });
  }
  out.push({
    Ligand_ID: "biphenyl",
    Docking_Score_kcal_mol: -9,
    [SCAFFOLD_COLUMN]: "c1ccc(-c2ccccc2)cc1",
    [CLUSTER_ID_COLUMN]: 2,
    [TANIMOTO_REFERENCE_COLUMN]: 0.21,
  });
  return out;
}

const OFF: DiversityView = { mode: "off", groupBy: "cluster", perGroup: 1, topN: 25 };

describe("DiverseHitsPanel", () => {
  it("reports what the table is showing while the view is off", () => {
    render(
      <DiverseHitsPanel rows={rows()} view={OFF} onViewChange={vi.fn()} shownCount={13} />,
    );
    expect(screen.getByTestId("diverse-hits-state")).toHaveTextContent(
      "Table shows all 13 filtered row(s)",
    );
  });

  it("explains the thinning, and that nothing was re-ranked", () => {
    render(
      <DiverseHitsPanel
        rows={rows()}
        view={{ mode: "diverse", groupBy: "scaffold", perGroup: 1, topN: 5 }}
        onViewChange={vi.fn()}
        shownCount={5}
      />,
    );
    const state = screen.getByTestId("diverse-hits-state");
    expect(state).toHaveTextContent("at most 1 per scaffold");
    expect(state).toHaveTextContent("Nothing is re-ranked");
  });

  it("hands the page a new view instead of filtering rows itself", async () => {
    const user = userEvent.setup();
    const onViewChange = vi.fn();
    render(
      <DiverseHitsPanel rows={rows()} view={OFF} onViewChange={onViewChange} shownCount={13} />,
    );
    await user.selectOptions(screen.getByLabelText(/Table shows/i), "diverse");
    expect(onViewChange).toHaveBeenCalledWith({ ...OFF, mode: "diverse" });
  });

  it("warns that the top of this list is one idea", () => {
    render(
      <DiverseHitsPanel rows={rows()} view={OFF} onViewChange={vi.fn()} shownCount={13} />,
    );
    expect(screen.getByTestId("diverse-hits-note")).toHaveTextContent("really 1 idea");
  });

  it("lists the chemotypes with the best-scoring member of each", () => {
    render(
      <DiverseHitsPanel rows={rows()} view={OFF} onViewChange={vi.fn()} shownCount={13} />,
    );
    expect(screen.getByText(/Chemotypes in this list \(2 groups\)/)).toBeInTheDocument();
    expect(screen.getByText("analogue_0")).toBeInTheDocument();
    expect(screen.getByText("biphenyl")).toBeInTheDocument();
    // The reference similarity travels with the group, so a rediscovery of the
    // known binder is visible before anything is ordered.
    expect(screen.getByText("0.82")).toBeInTheDocument();
  });

  it("says so when the rows carry no grouping columns", () => {
    render(
      <DiverseHitsPanel
        rows={[{ Ligand_ID: "a" }]}
        view={OFF}
        onViewChange={vi.fn()}
        shownCount={1}
      />,
    );
    expect(screen.getByText(/no scaffold or cluster columns yet/i)).toBeInTheDocument();
  });
});
