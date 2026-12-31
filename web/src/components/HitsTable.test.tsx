/**
 * The hit table a chemist actually sorts.
 *
 * `tsc` can see that the sort function exists; only a render can see that the
 * efficiency column reached the header row, that clicking it reorders the
 * rows on screen, and that a third click gives the score order back. The last
 * one matters commercially: the default order is what customers have been
 * buying, and it has to be one click away.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { HitsTable } from "./HitsTable";
import { type HitSort } from "../hitSort";
import { LIGAND_EFFICIENCY_COLUMN, SCORE_COLUMN } from "../derivedColumns";

const COLUMNS = ["Ligand_ID", SCORE_COLUMN, "Heavy_Atom_Count", LIGAND_EFFICIENCY_COLUMN];

/** Big compounds score best; small ones are the efficient ones. */
const ROWS = [
  { Ligand_ID: "big", Target: "T", [SCORE_COLUMN]: -11.5, Heavy_Atom_Count: 44, [LIGAND_EFFICIENCY_COLUMN]: 0.261 },
  { Ligand_ID: "medium", Target: "T", [SCORE_COLUMN]: -9.0, Heavy_Atom_Count: 26, [LIGAND_EFFICIENCY_COLUMN]: 0.346 },
  { Ligand_ID: "small", Target: "T", [SCORE_COLUMN]: -7.2, Heavy_Atom_Count: 12, [LIGAND_EFFICIENCY_COLUMN]: 0.6 },
];

function Harness({ rows = ROWS }: { rows?: Record<string, unknown>[] }) {
  const [sort, setSort] = useState<HitSort | null>(null);
  return (
    <HitsTable
      rows={rows}
      columns={COLUMNS}
      sort={sort}
      onSortChange={setSort}
      selectedKey={null}
      onSelect={() => undefined}
      emptyText="No rows."
    />
  );
}

function ligandOrder(): string[] {
  const body = screen.getAllByRole("rowgroup")[1];
  return within(body)
    .getAllByRole("row")
    .map((row) => within(row).getAllByRole("cell")[0].textContent ?? "");
}

describe("HitsTable", () => {
  it("shows the derived efficiency column with its honest label and caption", () => {
    render(<Harness />);
    const header = screen.getByRole("button", { name: /Ligand efficiency \(score-derived\)/ });
    expect(header).toBeInTheDocument();
    expect(header.getAttribute("title")).toContain("not a measured ligand efficiency");
    expect(screen.getByText(/Computed from the docking score, not measured/)).toBeInTheDocument();
  });

  it("starts in the order the API sent — the score order", () => {
    render(<Harness />);
    expect(ligandOrder()).toEqual(["big", "medium", "small"]);
  });

  it("sorts by ligand efficiency, best first, and reverses the hit list", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /Ligand efficiency/ }));
    expect(ligandOrder()).toEqual(["small", "medium", "big"]);
  });

  it("reverses on a second click and restores the API order on a third", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const header = screen.getByRole("button", { name: /Ligand efficiency/ });

    await user.click(header);
    expect(ligandOrder()).toEqual(["small", "medium", "big"]);
    await user.click(screen.getByRole("button", { name: /Ligand efficiency/ }));
    expect(ligandOrder()).toEqual(["big", "medium", "small"]);
    await user.click(screen.getByRole("button", { name: /Ligand efficiency/ }));
    expect(ligandOrder()).toEqual(["big", "medium", "small"]);
    expect(screen.getByRole("columnheader", { name: /Ligand efficiency/ })).toHaveAttribute(
      "aria-sort",
      "none",
    );
  });

  it("marks the sorted column for assistive technology", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /Heavy atoms/ }));
    expect(screen.getByRole("columnheader", { name: /Heavy atoms/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
  });

  it("sorts by the raw docking score with the best (most negative) first", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["big", "medium", "small"]);
    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["small", "medium", "big"]);
  });

  it("sorts text columns too", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: /Ligand ID/ }));
    expect(ligandOrder()).toEqual(["big", "medium", "small"]);
  });

  it("renders the empty message without a crash", () => {
    render(
      <HitsTable
        rows={[]}
        columns={COLUMNS}
        sort={null}
        onSortChange={() => undefined}
        selectedKey={null}
        onSelect={() => undefined}
        emptyText="No rows match the current filters."
      />,
    );
    expect(screen.getByText("No rows match the current filters.")).toBeInTheDocument();
  });
});

/**
 * On a GNINA run ranked on the CNN affinity the docking score column holds a
 * predicted pK, where HIGHER is better. The header's first click used to sort
 * it ascending, worst compound first. Rows arrive in the API's own order, best
 * first, which is what a customer sees before touching the header.
 */
describe("HitsTable on a run ranked on GNINA's CNN affinity", () => {
  const pk = (id: string, value: number) => ({
    Ligand_ID: id,
    Target: "T",
    Scoring_Engine: "gnina",
    [SCORE_COLUMN]: value,
    CNN_Affinity_pK: value,
  });
  const GNINA_ROWS = [pk("strong", 9.1), pk("medium", 7.8), pk("weak", 6.5)];

  it("sorts the highest pK first on the first click, reverses on the second, restores on the third", async () => {
    const user = userEvent.setup();
    render(<Harness rows={GNINA_ROWS} />);
    expect(ligandOrder()).toEqual(["strong", "medium", "weak"]);

    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["strong", "medium", "weak"]);
    expect(screen.getByRole("columnheader", { name: /Docking score/ })).toHaveAttribute(
      "aria-sort",
      "descending",
    );

    // Reversed, not cleared. This is the step that fails if `nextSort` decides
    // reverse-or-clear against `bestFirstDirection(column)` without the rows:
    // that answer is the Vina one ("asc"), the sort in force is "desc", and the
    // click wipes the sort instead of flipping it.
    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["weak", "medium", "strong"]);
    expect(screen.getByRole("columnheader", { name: /Docking score/ })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );

    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["strong", "medium", "weak"]);
    expect(screen.getByRole("columnheader", { name: /Docking score/ })).toHaveAttribute(
      "aria-sort",
      "none",
    );
  });

  it("opens on the best pK even when the API sent the rows the other way round", async () => {
    const user = userEvent.setup();
    render(<Harness rows={[pk("weak", 6.5), pk("strong", 9.1)]} />);
    await user.click(screen.getByRole("button", { name: /Docking score/ }));
    expect(ligandOrder()).toEqual(["strong", "weak"]);
  });
});

describe("HitsTable cross-scale warning", () => {
  const MIXED = [
    { Ligand_ID: "vina_hit", Target: "T", Scoring_Engine: "vina", [SCORE_COLUMN]: -9.4, [LIGAND_EFFICIENCY_COLUMN]: 0.48 },
    { Ligand_ID: "vinardo_hit", Target: "T", Scoring_Engine: "vinardo", [SCORE_COLUMN]: -6.1, [LIGAND_EFFICIENCY_COLUMN]: 0.55 },
  ];

  it("warns, but still sorts, when an efficiency sort spans two engines", () => {
    render(
      <HitsTable
        rows={MIXED}
        columns={COLUMNS}
        sort={{ column: LIGAND_EFFICIENCY_COLUMN, direction: "desc" }}
        onSortChange={() => undefined}
        selectedKey={null}
        onSelect={() => undefined}
        emptyText="No rows."
      />,
    );
    expect(screen.getByTestId("hits-cross-scale-warning")).toHaveTextContent(/Vina and Vinardo/);
    expect(ligandOrder()).toEqual(["vinardo_hit", "vina_hit"]);
  });

  it("stays quiet in the API's own order", () => {
    render(
      <HitsTable
        rows={MIXED}
        columns={COLUMNS}
        sort={null}
        onSortChange={() => undefined}
        selectedKey={null}
        onSelect={() => undefined}
        emptyText="No rows."
      />,
    );
    expect(screen.queryByTestId("hits-cross-scale-warning")).toBeNull();
  });
});
