/**
 * The browser's copy of the diversity arithmetic.
 *
 * The headline case is the same one the Python suite asserts
 * (`tests/test_scaffold_diversity.py`): a hit list of twenty analogues of one
 * scaffold plus three distinct chemotypes, where the raw top-5 is one idea and
 * the diverse top-5 is four. Both implementations must agree, because the
 * figure on screen and the figure in the CSV are read as the same number.
 */
import { describe, expect, it } from "vitest";
import {
  ACYCLIC_LABEL,
  CLUSTER_ID_COLUMN,
  SCAFFOLD_COLUMN,
  applyDiversityView,
  diverseTopN,
  diversityNote,
  diversitySummary,
  groupKey,
  groupRows,
  type HitRow,
} from "./diversity";

const ANALOGUE_SCAFFOLD = "O=C1CN=C(c2ccccc2)c2ccccc2N1";
const BIPHENYL_SCAFFOLD = "c1ccc(-c2ccccc2)cc1";
const INDOLE_SCAFFOLD = "c1ccc2[nH]ccc2c1";
const STEROID_SCAFFOLD = "O=C1CCC2C3CCC4CCCC4C3CCC2=C1";

/** 20 analogues of one scaffold, then 3 distinct chemotypes, already ranked. */
function hitList(): HitRow[] {
  const rows: HitRow[] = [];
  for (let i = 0; i < 20; i++) {
    rows.push({
      Ligand_ID: `analogue_${String(i).padStart(2, "0")}`,
      Docking_Score_kcal_mol: -11 + i * 0.05,
      [SCAFFOLD_COLUMN]: ANALOGUE_SCAFFOLD,
      [CLUSTER_ID_COLUMN]: 1,
    });
  }
  rows.push({
    Ligand_ID: "biphenyl_acid",
    Docking_Score_kcal_mol: -9,
    [SCAFFOLD_COLUMN]: BIPHENYL_SCAFFOLD,
    [CLUSTER_ID_COLUMN]: 2,
  });
  rows.push({
    Ligand_ID: "indole_ether",
    Docking_Score_kcal_mol: -9,
    [SCAFFOLD_COLUMN]: INDOLE_SCAFFOLD,
    [CLUSTER_ID_COLUMN]: 3,
  });
  rows.push({
    Ligand_ID: "steroid",
    Docking_Score_kcal_mol: -9,
    [SCAFFOLD_COLUMN]: STEROID_SCAFFOLD,
    [CLUSTER_ID_COLUMN]: 4,
  });
  return rows;
}

describe("diverseTopN", () => {
  it("turns a top-5 of five analogues into three chemotypes plus two", () => {
    const rows = hitList();
    expect(rows.slice(0, 5).map((r) => r.Ligand_ID)).toEqual([
      "analogue_00",
      "analogue_01",
      "analogue_02",
      "analogue_03",
      "analogue_04",
    ]);
    expect(new Set(rows.slice(0, 5).map((r) => r[SCAFFOLD_COLUMN])).size).toBe(1);

    const diverse = diverseTopN(rows, 5, { groupBy: "scaffold" });
    expect(diverse.map((r) => r.Ligand_ID)).toEqual([
      "analogue_00",
      "biphenyl_acid",
      "indole_ether",
      "steroid",
      "analogue_01",
    ]);
    expect(new Set(diverse.map((r) => r[SCAFFOLD_COLUMN])).size).toBe(4);
  });

  it("takes perGroup rows from each group before a further one from any", () => {
    const diverse = diverseTopN(hitList(), 6, { groupBy: "scaffold", perGroup: 2 });
    expect(diverse.map((r) => r.Ligand_ID)).toEqual([
      "analogue_00",
      "biphenyl_acid",
      "indole_ether",
      "steroid",
      "analogue_01",
      "analogue_02",
    ]);
  });

  it("never re-ranks: the order inside a group is the order given", () => {
    const rows = hitList().slice().reverse();
    const diverse = diverseTopN(rows, 4, { groupBy: "scaffold" });
    expect(diverse[0].Ligand_ID).toBe("steroid");
    expect(diverse.at(-1)?.Ligand_ID).toBe("analogue_19");
  });

  it("thins the top of a list without shortening it", () => {
    const rows = hitList();
    expect(diverseTopN(rows, rows.length, { groupBy: "scaffold" })).toHaveLength(rows.length);
    expect(diverseTopN(rows, 0)).toEqual([]);
    expect(diverseTopN([], 5)).toEqual([]);
  });

  it("leaves ungrouped rows out of the passes but still in the list", () => {
    const rows: HitRow[] = [
      { Ligand_ID: "unknown" },
      { Ligand_ID: "a1", [CLUSTER_ID_COLUMN]: 1 },
      { Ligand_ID: "a2", [CLUSTER_ID_COLUMN]: 1 },
      { Ligand_ID: "b1", [CLUSTER_ID_COLUMN]: 2 },
    ];
    expect(diverseTopN(rows, 4).map((r) => r.Ligand_ID)).toEqual(["a1", "b1", "unknown", "a2"]);
  });
});

describe("groupKey", () => {
  it("reads nothing out of a blank or NaN cell", () => {
    expect(groupKey({ [CLUSTER_ID_COLUMN]: "nan" }, "cluster")).toBeNull();
    expect(groupKey({ [CLUSTER_ID_COLUMN]: "" }, "cluster")).toBeNull();
    expect(groupKey({}, "scaffold")).toBeNull();
    expect(groupKey({ [CLUSTER_ID_COLUMN]: 3 }, "cluster")).toBe("cluster:3");
    expect(groupKey({ [SCAFFOLD_COLUMN]: ACYCLIC_LABEL }, "scaffold")).toBe(ACYCLIC_LABEL);
  });
});

describe("diversitySummary", () => {
  it("counts scaffolds overall and in the top slices of the ranked list", () => {
    const summary = diversitySummary(hitList());
    expect(summary.rows).toBe(23);
    expect(summary.scaffoldsTotal).toBe(4);
    expect(summary.clustersTotal).toBe(4);
    expect([summary.top1pctRows, summary.top1pctScaffolds]).toEqual([1, 1]);
    expect([summary.top5pctRows, summary.top5pctScaffolds]).toEqual([2, 1]);
    expect([summary.top10Rows, summary.top10Scaffolds]).toEqual([10, 1]);
    expect(summary.largestClusterSize).toBe(20);
    expect(summary.largestScaffold).toBe(ANALOGUE_SCAFFOLD);
    expect(summary.unavailable).toBe(false);
  });

  it("says a collapsed top-10 is really N ideas", () => {
    const summary = diversitySummary(hitList());
    expect(summary.note).toContain("really 1 idea");
    expect(summary.note).toContain("structural grouping, not a med-chem series");
  });

  it("says nothing when the top of the list is genuinely diverse", () => {
    const rows: HitRow[] = [
      { Ligand_ID: "a", [SCAFFOLD_COLUMN]: ANALOGUE_SCAFFOLD, [CLUSTER_ID_COLUMN]: 1 },
      { Ligand_ID: "b", [SCAFFOLD_COLUMN]: BIPHENYL_SCAFFOLD, [CLUSTER_ID_COLUMN]: 2 },
      { Ligand_ID: "c", [SCAFFOLD_COLUMN]: INDOLE_SCAFFOLD, [CLUSTER_ID_COLUMN]: 3 },
      { Ligand_ID: "d", [SCAFFOLD_COLUMN]: STEROID_SCAFFOLD, [CLUSTER_ID_COLUMN]: 4 },
    ];
    const summary = diversitySummary(rows);
    expect(summary.top10Scaffolds).toBe(4);
    expect(summary.note).toBeNull();
    expect(diversityNote(summary)).toBeNull();
  });

  it("reports columns that are absent as unavailable, not as zero ideas", () => {
    const summary = diversitySummary([{ Ligand_ID: "a" }, { Ligand_ID: "b" }]);
    expect(summary.unavailable).toBe(true);
    expect(summary.note).toBeNull();
    expect(diversitySummary([]).unavailable).toBe(true);
  });

  it("counts acyclic and ungrouped rows separately", () => {
    const rows: HitRow[] = [
      { Ligand_ID: "a", [SCAFFOLD_COLUMN]: ACYCLIC_LABEL, [CLUSTER_ID_COLUMN]: 1 },
      { Ligand_ID: "b", [SCAFFOLD_COLUMN]: ACYCLIC_LABEL, [CLUSTER_ID_COLUMN]: 1 },
      { Ligand_ID: "c" },
    ];
    const summary = diversitySummary(rows);
    expect(summary.acyclicRows).toBe(2);
    expect(summary.ungroupedRows).toBe(1);
  });
});

describe("groupRows", () => {
  it("lists the biggest chemotype first and names the unreadable rows", () => {
    const groups = groupRows([...hitList(), { Ligand_ID: "unknown" }], "scaffold");
    expect(groups[0].rows).toHaveLength(20);
    expect(groups[0].label).toBe(ANALOGUE_SCAFFOLD);
    expect(groups.at(-1)?.label).toBe("No scaffold (SMILES unreadable)");
  });

  it("labels a cluster group with the scaffold of its best member", () => {
    const groups = groupRows(hitList(), "cluster");
    expect(groups[0].label).toBe(`Cluster 1 — ${ANALOGUE_SCAFFOLD}`);
  });
});

describe("applyDiversityView", () => {
  it("is a no-op until the user asks for the lens", () => {
    const rows = hitList();
    expect(applyDiversityView(rows, { mode: "off", groupBy: "cluster", perGroup: 1, topN: 5 })).toBe(
      rows,
    );
    expect(
      applyDiversityView(rows, { mode: "diverse", groupBy: "scaffold", perGroup: 1, topN: 5 }).map(
        (r) => r.Ligand_ID,
      ),
    ).toEqual(["analogue_00", "biphenyl_acid", "indole_ether", "steroid", "analogue_01"]);
  });
});
