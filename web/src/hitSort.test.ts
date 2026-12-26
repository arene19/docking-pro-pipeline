/**
 * Hit-table sorting: which way is "better", and how a user gets back.
 */
import { describe, expect, it } from "vitest";
import { bestFirstDirection, nextSort, sortHitRows } from "./hitSort";
import { LIGAND_EFFICIENCY_COLUMN, SCORE_COLUMN } from "./derivedColumns";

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
