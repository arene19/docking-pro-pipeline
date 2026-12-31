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

/**
 * On a GNINA run that ranks on the CNN affinity, `Docking_Score_kcal_mol` holds
 * a predicted pK, where a HIGHER number is the better compound. The first click
 * on that header used to sort ascending whatever the rows held, which put the
 * worst compound first. The direction is read from the rows, never from the
 * column name, and never changes for a Vina or Vinardo run.
 */
describe("the raw score on a run ranked on GNINA's CNN affinity", () => {
  const pk = (id: string, value: number) => ({
    Ligand_ID: id,
    [SCORING_ENGINE_COLUMN]: "gnina",
    [SCORE_COLUMN]: value,
    [CNN_AFFINITY_COLUMN]: value,
  });
  const vina = (id: string, value: number) => ({
    Ligand_ID: id,
    [SCORING_ENGINE_COLUMN]: "vina",
    [SCORE_COLUMN]: value,
  });
  /** A GNINA row whose CNN rescoring gave nothing: it carries the Vina score. */
  const gninaFallback = (id: string, value: number) => ({
    Ligand_ID: id,
    [SCORING_ENGINE_COLUMN]: "gnina",
    [SCORE_COLUMN]: value,
    [CNN_AFFINITY_COLUMN]: null,
  });
  /** A row with no score at all: it says nothing about the column's scale. */
  const blank = (id: string, value: unknown) => ({
    Ligand_ID: id,
    [SCORING_ENGINE_COLUMN]: "vina",
    [SCORE_COLUMN]: value,
  });
  const ids = (list: Record<string, unknown>[]) => list.map((r) => r.Ligand_ID);

  it("puts the highest pK first on the first click", () => {
    const gnina = [pk("weak", 6.5), pk("strong", 9.1)];
    const first = nextSort(null, SCORE_COLUMN, gnina);
    expect(first).toEqual({ column: SCORE_COLUMN, direction: "desc" });
    expect(ids(sortHitRows(gnina, first))).toEqual(["strong", "weak"]);
  });

  it("still puts the most negative kcal/mol first for Vina and Vinardo", () => {
    for (const engine of ["vina", "vinardo"]) {
      const run = [
        { Ligand_ID: "weak", [SCORING_ENGINE_COLUMN]: engine, [SCORE_COLUMN]: -6.5 },
        { Ligand_ID: "strong", [SCORING_ENGINE_COLUMN]: engine, [SCORE_COLUMN]: -9.1 },
      ];
      const first = nextSort(null, SCORE_COLUMN, run);
      expect(first).toEqual({ column: SCORE_COLUMN, direction: "asc" });
      expect(ids(sortHitRows(run, first))).toEqual(["strong", "weak"]);
    }
  });

  it("reads best-first direction off the rows, not the column name", () => {
    expect(bestFirstDirection(SCORE_COLUMN, [pk("a", 6.5), pk("b", 9.1)])).toBe("desc");
    expect(bestFirstDirection(SCORE_COLUMN, [vina("a", -6.5), vina("b", -9.1)])).toBe("asc");
    // No rows to read: the Vina answer, which is what every earlier caller got.
    expect(bestFirstDirection(SCORE_COLUMN)).toBe("asc");
    expect(bestFirstDirection(SCORE_COLUMN, [])).toBe("asc");
  });

  it("keeps ascending for a GNINA run with CNN scoring off, which holds Vina kcal/mol", () => {
    const off = [gninaFallback("a", -7.0), gninaFallback("b", -9.4)];
    const noColumn = [
      { Ligand_ID: "a", [SCORING_ENGINE_COLUMN]: "gnina", [SCORE_COLUMN]: -7.0 },
      { Ligand_ID: "b", [SCORING_ENGINE_COLUMN]: "gnina", [SCORE_COLUMN]: -9.4 },
    ];
    for (const run of [off, noColumn]) {
      const first = nextSort(null, SCORE_COLUMN, run);
      expect(first?.direction).toBe("asc");
      expect(ids(sortHitRows(run, first))).toEqual(["b", "a"]);
    }
  });

  it("does not take a GNINA score that differs from its CNN affinity for a pK", () => {
    // The export rule: a row is CNN-ranked only when its score IS the CNN value.
    const run = [
      { ...vina("a", -7.0), [SCORING_ENGINE_COLUMN]: "gnina", [CNN_AFFINITY_COLUMN]: 6.2 },
      { ...vina("b", -9.4), [SCORING_ENGINE_COLUMN]: "gnina", [CNN_AFFINITY_COLUMN]: 8.1 },
    ];
    expect(bestFirstDirection(SCORE_COLUMN, run)).toBe("asc");
  });

  it("cycles best-first, reversed, then the API's own order on a pK column", () => {
    const gnina = [pk("weak", 6.5), pk("strong", 9.1)];
    const first = nextSort(null, SCORE_COLUMN, gnina);
    const second = nextSort(first, SCORE_COLUMN, gnina);
    // Reversed, not cleared: the reverse-or-clear test must use the same rows as
    // the first click, or a pK column's second click wipes the sort instead.
    expect(second).toEqual({ column: SCORE_COLUMN, direction: "asc" });
    expect(ids(sortHitRows(gnina, second))).toEqual(["weak", "strong"]);
    expect(nextSort(second, SCORE_COLUMN, gnina)).toBeNull();
  });

  it("follows the majority when a few rows fell back to the Vina score", () => {
    const run = [
      pk("p65", 6.5),
      pk("p91", 9.1),
      pk("p78", 7.8),
      gninaFallback("fallback", -8.8),
    ];
    const first = nextSort(null, SCORE_COLUMN, run);
    expect(first?.direction).toBe("desc");
    // The minority row is sorted on the same axis, so a kcal/mol value reads as
    // a very low pK and lands last. Its scale is different; this does not fix that.
    expect(ids(sortHitRows(run, first))).toEqual(["p91", "p78", "p65", "fallback"]);
  });

  it("stays ascending when pK rows are the minority", () => {
    const run = [vina("v95", -9.5), vina("v82", -8.2), vina("v70", -7.0), pk("p65", 6.5)];
    const first = nextSort(null, SCORE_COLUMN, run);
    expect(first?.direction).toBe("asc");
    expect(ids(sortHitRows(run, first))).toEqual(["v95", "v82", "v70", "p65"]);
  });

  it("breaks a tie towards ascending, the Vina answer", () => {
    expect(bestFirstDirection(SCORE_COLUMN, [pk("a", 9.1), vina("b", -9.1)])).toBe("asc");
    expect(
      bestFirstDirection(SCORE_COLUMN, [pk("a", 9.1), pk("b", 8.1), vina("c", -9.1), vina("d", -8.1)]),
    ).toBe("asc");
  });

  it("counts only the rows that carry a score", () => {
    // Two pK rows among five blank-score rows: against all seven they would be a
    // minority, against the two that have a score they are all of them.
    const run = [
      pk("a", 6.5),
      pk("b", 9.1),
      blank("c", null),
      blank("d", ""),
      blank("e", "n/a"),
      blank("f", undefined),
      blank("g", Number.NaN),
    ];
    expect(bestFirstDirection(SCORE_COLUMN, run)).toBe("desc");
  });

  it("leaves every other column's first click alone", () => {
    const gnina = [pk("weak", 6.5), pk("strong", 9.1)];
    expect(bestFirstDirection("Ligand_ID", gnina)).toBe("asc");
    expect(bestFirstDirection(LIGAND_EFFICIENCY_COLUMN, gnina)).toBe("desc");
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
