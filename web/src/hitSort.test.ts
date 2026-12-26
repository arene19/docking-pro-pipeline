/**
 * Hit-table sorting: which way is "better", and how a user gets back.
 */
import { describe, expect, it } from "vitest";
import {
  bestFirstDirection,
  crossScaleWarning,
  initialHitSort,
  nextSort,
  sortHitRows,
} from "./hitSort";
import {
  LIGAND_EFFICIENCY_COLUMN,
  SCORE_COLUMN,
  SCORING_ENGINE_COLUMN,
  CNN_AFFINITY_COLUMN,
  POSE_STRAIN_COLUMN,
} from "./derivedColumns";

const rows = [
  { Ligand_ID: "a", [SCORE_COLUMN]: -7.0, [LIGAND_EFFICIENCY_COLUMN]: 0.7 },
  { Ligand_ID: "b", [SCORE_COLUMN]: -9.5, [LIGAND_EFFICIENCY_COLUMN]: 0.3 },
  { Ligand_ID: "c", [SCORE_COLUMN]: -8.2, [LIGAND_EFFICIENCY_COLUMN]: 0.5 },
  { Ligand_ID: "d", [SCORE_COLUMN]: null, [LIGAND_EFFICIENCY_COLUMN]: null },
];

describe("bestFirstDirection", () => {
  it("is descending for a higher-is-better derived column", () => {
    expect(bestFirstDirection(LIGAND_EFFICIENCY_COLUMN)).toBe("desc");
  });

  it("is ascending for the raw docking score, where lower is better", () => {
    expect(bestFirstDirection(SCORE_COLUMN)).toBe("asc");
  });

  it("is ascending for an ordinary text column", () => {
    expect(bestFirstDirection("Ligand_ID")).toBe("asc");
  });
});

describe("nextSort", () => {
  it("cycles best-first, reversed, then back to the API's own order", () => {
    const first = nextSort(null, LIGAND_EFFICIENCY_COLUMN);
    expect(first).toEqual({ column: LIGAND_EFFICIENCY_COLUMN, direction: "desc" });
    const second = nextSort(first, LIGAND_EFFICIENCY_COLUMN);
    expect(second).toEqual({ column: LIGAND_EFFICIENCY_COLUMN, direction: "asc" });
    expect(nextSort(second, LIGAND_EFFICIENCY_COLUMN)).toBeNull();
  });

  it("starts a new column fresh", () => {
    const current = { column: SCORE_COLUMN, direction: "asc" as const };
    expect(nextSort(current, LIGAND_EFFICIENCY_COLUMN)).toEqual({
      column: LIGAND_EFFICIENCY_COLUMN,
      direction: "desc",
    });
  });
});

describe("sortHitRows", () => {
  it("leaves the rows untouched with no sort", () => {
    expect(sortHitRows(rows, null).map((r) => r.Ligand_ID)).toEqual(["a", "b", "c", "d"]);
  });

  it("ranks by ligand efficiency, best first", () => {
    const sorted = sortHitRows(rows, { column: LIGAND_EFFICIENCY_COLUMN, direction: "desc" });
    expect(sorted.map((r) => r.Ligand_ID)).toEqual(["a", "c", "b", "d"]);
  });

  it("ranks by raw score, best first — a different order", () => {
    const sorted = sortHitRows(rows, { column: SCORE_COLUMN, direction: "asc" });
    expect(sorted.map((r) => r.Ligand_ID)).toEqual(["b", "c", "a", "d"]);
  });

  it("keeps blank cells last in either direction", () => {
    expect(
      sortHitRows(rows, { column: LIGAND_EFFICIENCY_COLUMN, direction: "asc" }).map(
        (r) => r.Ligand_ID,
      ),
    ).toEqual(["b", "c", "a", "d"]);
  });

  it("does not mutate the rows it was given", () => {
    const original = [...rows];
    sortHitRows(rows, { column: SCORE_COLUMN, direction: "asc" });
    expect(rows).toEqual(original);
  });
});

describe("initialHitSort", () => {
  it("opens on ligand efficiency when this run's score tracks size", () => {
    expect(initialHitSort(true)).toEqual({
      column: LIGAND_EFFICIENCY_COLUMN,
      direction: "desc",
    });
  });

  it("leaves the API's own score order alone when it does not", () => {
    expect(initialHitSort(false)).toBeNull();
  });
});

describe("crossScaleWarning", () => {
  const mixed = [
    { Ligand_ID: "a", [SCORING_ENGINE_COLUMN]: "vina", [SCORE_COLUMN]: -9.1 },
    { Ligand_ID: "b", [SCORING_ENGINE_COLUMN]: "vinardo", [SCORE_COLUMN]: -6.4 },
  ];
  const oneEngine = [
    { Ligand_ID: "a", [SCORING_ENGINE_COLUMN]: "vina", [SCORE_COLUMN]: -9.1 },
    { Ligand_ID: "b", [SCORING_ENGINE_COLUMN]: "vina", [SCORE_COLUMN]: -8.2 },
  ];

  it("warns when an efficiency sort spans two score scales", () => {
    const warning = crossScaleWarning(mixed, {
      column: LIGAND_EFFICIENCY_COLUMN,
      direction: "desc",
    });
    expect(warning).toContain("Vina and Vinardo");
    expect(warning).toContain("not comparable");
  });

  it("warns on the raw score column too, for the same reason", () => {
    expect(crossScaleWarning(mixed, { column: SCORE_COLUMN, direction: "asc" })).toContain(
      "different scales",
    );
  });

  it("says nothing when every row is on one scale", () => {
    expect(
      crossScaleWarning(oneEngine, { column: LIGAND_EFFICIENCY_COLUMN, direction: "desc" }),
    ).toBeNull();
  });

  it("says nothing for a sort that does not compare scores", () => {
    expect(crossScaleWarning(mixed, { column: "Ligand_ID", direction: "asc" })).toBeNull();
    expect(crossScaleWarning(mixed, { column: "Heavy_Atom_Count", direction: "asc" })).toBeNull();
  });

  it("says nothing for a derived column that is not computed from the score", () => {
    // What Q5 and Q6 will add: a pose RMSD or a scaffold id is the same number
    // whatever engine scored the row, so sorting it across engines is fine. The
    // `Score_Derived_` prefix, not the sort direction, is what marks a column as
    // carrying the score's scale.
    expect(crossScaleWarning(mixed, { column: "Pose_RMSD_A", direction: "asc" })).toBeNull();
    expect(crossScaleWarning(mixed, { column: "Scaffold_Cluster_ID", direction: "asc" })).toBeNull();
    // The shipped case rather than a placeholder: pose strain is an MMFF94s/UFF
    // energy difference, computed from the geometry and not from the docking
    // score, so it means the same thing on a Vina row and a Vinardo row.
    expect(
      crossScaleWarning(mixed, { column: POSE_STRAIN_COLUMN, direction: "asc" }),
    ).toBeNull();
  });

  it("says nothing in the API's own order, which groups by engine already", () => {
    expect(crossScaleWarning(mixed, null)).toBeNull();
  });

  it("treats a GNINA run with CNN scoring off as the Vina scale it is", () => {
    const gninaWithoutCnn = [
      ...oneEngine,
      { Ligand_ID: "c", [SCORING_ENGINE_COLUMN]: "gnina", [SCORE_COLUMN]: -8.8 },
    ];
    expect(
      crossScaleWarning(gninaWithoutCnn, {
        column: LIGAND_EFFICIENCY_COLUMN,
        direction: "desc",
      }),
    ).toBeNull();
  });

  it("ignores rows ranked on a CNN affinity, which carry no efficiency at all", () => {
    const cnnRanked = [
      ...oneEngine,
      {
        Ligand_ID: "c",
        [SCORING_ENGINE_COLUMN]: "gnina",
        [SCORE_COLUMN]: 6.4,
        [CNN_AFFINITY_COLUMN]: 6.4,
      },
    ];
    expect(
      crossScaleWarning(cnnRanked, { column: LIGAND_EFFICIENCY_COLUMN, direction: "desc" }),
    ).toBeNull();
  });
});
