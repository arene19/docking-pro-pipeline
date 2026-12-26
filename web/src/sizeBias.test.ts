/**
 * The size-bias measurement behind the Results scatter.
 *
 * The figure is the part of this feature a chemist actually looks at, so the
 * arithmetic under it is pinned here rather than left to the eye.
 */
import { describe, expect, it } from "vitest";
import { efficiencyScales, leastSquares, pearson, scoreSizeBias } from "./sizeBias";

function ladder(): Record<string, unknown>[] {
  // score = -(4 + 0.22 * heavy): exactly the bias the feature is about.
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

describe("pearson", () => {
  it("is -1 for a perfectly decreasing line", () => {
    expect(pearson([1, 2, 3, 4], [4, 3, 2, 1])).toBeCloseTo(-1, 10);
  });

  it("is +1 for a perfectly increasing line", () => {
    expect(pearson([1, 2, 3, 4], [2, 4, 6, 8])).toBeCloseTo(1, 10);
  });

  it("is null with fewer than three points or no spread", () => {
    expect(pearson([1, 2], [3, 4])).toBeNull();
    expect(pearson([5, 5, 5], [1, 2, 3])).toBeNull();
  });
});

describe("leastSquares", () => {
  it("recovers the slope and intercept of an exact line", () => {
    const fit = leastSquares([1, 2, 3, 4], [-4.22, -4.44, -4.66, -4.88]);
    expect(fit).not.toBeNull();
    expect(fit!.slope).toBeCloseTo(-0.22, 8);
    expect(fit!.intercept).toBeCloseTo(-4.0, 8);
  });
});

describe("scoreSizeBias", () => {
  it("measures the heavy-atom bias and recommends an efficiency sort", () => {
    const bias = scoreSizeBias(ladder());
    expect(bias.n).toBe(11);
    expect(bias.r).toBeCloseTo(-1, 6);
    expect(bias.strong).toBe(true);
    expect(bias.trend!.slope).toBeCloseTo(-0.22, 6);
    expect(bias.note).toContain("Pearson r = -1.00");
    expect(bias.note).toContain("ligand efficiency");
  });

  it("says nothing when the score does not track size", () => {
    const rows = [10, 20, 30, 40].map((heavy, i) => ({
      Ligand_ID: `l${i}`,
      Scoring_Engine: "vina",
      Heavy_Atom_Count: heavy,
      Docking_Score_kcal_mol: -7.5,
    }));
    const bias = scoreSizeBias(rows);
    expect(bias.r).toBeNull();
    expect(bias.strong).toBe(false);
    expect(bias.note).toBeNull();
  });

  it("ignores rows ranked on a CNN affinity, whose score is not in kcal/mol", () => {
    const rows = ladder().map((r) => ({
      ...r,
      Scoring_Engine: "gnina",
      CNN_Affinity_kcal_mol: r.Docking_Score_kcal_mol,
    }));
    const bias = scoreSizeBias(rows);
    expect(bias.n).toBe(0);
    expect(bias.r).toBeNull();
  });

  it("keeps a GNINA run with CNN scoring off, which ranks on the Vina affinity", () => {
    // cnn_scoring: none, and any tier without the GNINA feature, leave the Vina
    // kcal/mol score in the score column under a "gnina" engine name. Dropping
    // those rows would measure the bias on a subset of the run.
    const rows = ladder().map((r) => ({ ...r, Scoring_Engine: "gnina" }));
    const bias = scoreSizeBias(rows);
    expect(bias.n).toBe(rows.length);
    expect(bias.r).not.toBeNull();
  });

  it("separates the two scales a mixed run carries", () => {
    const mixed = [
      ...ladder().map((r) => ({ ...r, Scoring_Engine: "vina" })),
      ...ladder().map((r) => ({ ...r, Scoring_Engine: "vinardo" })),
    ];
    expect(efficiencyScales(mixed)).toEqual(["vina", "vinardo"]);
    // A GNINA run with CNN scoring off is on the Vina scale, not a third one.
    expect(efficiencyScales(ladder().map((r) => ({ ...r, Scoring_Engine: "gnina" })))).toEqual([
      "vina",
    ]);
  });

  it("keeps Vinardo rows, which are kcal/mol, and blank-engine legacy rows", () => {
    const vinardo = ladder().map((r) => ({ ...r, Scoring_Engine: "vinardo" }));
    const legacy = ladder().map((r) => ({ ...r, Scoring_Engine: undefined }));
    expect(scoreSizeBias(vinardo).n).toBe(11);
    expect(scoreSizeBias(legacy).n).toBe(11);
  });

  it("skips rows missing either value, and numeric strings still count", () => {
    const rows = [
      { Scoring_Engine: "vina", Heavy_Atom_Count: 10, Docking_Score_kcal_mol: -6.2 },
      { Scoring_Engine: "vina", Heavy_Atom_Count: null, Docking_Score_kcal_mol: -7.0 },
      { Scoring_Engine: "vina", Heavy_Atom_Count: 20, Docking_Score_kcal_mol: null },
      { Scoring_Engine: "vina", Heavy_Atom_Count: "25", Docking_Score_kcal_mol: "-9.5" },
    ];
    const bias = scoreSizeBias(rows);
    expect(bias.n).toBe(2);
    expect(bias.points.map((p) => p.heavyAtoms)).toEqual([10, 25]);
  });
});
