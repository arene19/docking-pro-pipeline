import { describe, expect, it } from "vitest";

import { entryHasBindingSite, siteIsCocrystalOnly } from "./bindingSite";

const DEMO = {
  active: true,
  pdb_id: "6WV3",
  chain: "A",
  native_ligand_resname: "SWF",
  padding: 6.0,
};

describe("entryHasBindingSite", () => {
  it("accepts the shipped demo once the server confirms its co-crystal ligand", () => {
    // F10: this returned false, so Continue on step 2 stayed disabled on the
    // one structure the product ships.
    expect(entryHasBindingSite(DEMO, "VKORC1_Human", ["VKORC1_Human"])).toBe(true);
  });

  it("does not accept a configured resname the server did not confirm", () => {
    // The residue has to be in the structure. The config alone cannot say so,
    // and claiming a site here would send the user to a run that cannot
    // resolve a box.
    expect(entryHasBindingSite(DEMO, "VKORC1_Human", [])).toBe(false);
    expect(entryHasBindingSite(DEMO, "VKORC1_Human", undefined)).toBe(false);
  });

  it("only accepts the target the server named", () => {
    expect(entryHasBindingSite(DEMO, "Other_Target", ["VKORC1_Human"])).toBe(false);
    expect(entryHasBindingSite(DEMO, null, ["VKORC1_Human"])).toBe(false);
  });

  it("still accepts a typed box with no server confirmation", () => {
    const typed = { force_center: [1, 2, 3], force_size: [20, 20, 20] };
    expect(entryHasBindingSite(typed, "VKORC1_Human", undefined)).toBe(true);
  });

  it("still accepts an applied pocket with no server confirmation", () => {
    expect(entryHasBindingSite({ selected_pocket: 1 }, "VKORC1_Human", undefined)).toBe(true);
    // 0 is a pocket id, not an absent one.
    expect(entryHasBindingSite({ selected_pocket: 0 }, "VKORC1_Human", undefined)).toBe(true);
  });

  it("rejects a short or malformed box rather than reading it as a site", () => {
    expect(
      entryHasBindingSite({ force_center: [1, 2], force_size: [20, 20, 20] }, "T", undefined),
    ).toBe(false);
    expect(entryHasBindingSite({ force_center: [1, 2, 3] }, "T", undefined)).toBe(false);
  });

  it("rejects a receptor it was given nothing for", () => {
    expect(entryHasBindingSite(undefined, "VKORC1_Human", ["VKORC1_Human"])).toBe(false);
    expect(entryHasBindingSite({}, "VKORC1_Human", [])).toBe(false);
  });
});

describe("siteIsCocrystalOnly", () => {
  it("is true for the demo, which has no typed box and no applied pocket", () => {
    expect(siteIsCocrystalOnly(DEMO, "VKORC1_Human", ["VKORC1_Human"])).toBe(true);
  });

  it("is false once the user has applied a pocket or typed a box", () => {
    expect(
      siteIsCocrystalOnly({ ...DEMO, selected_pocket: 2 }, "VKORC1_Human", ["VKORC1_Human"]),
    ).toBe(false);
    expect(
      siteIsCocrystalOnly(
        { ...DEMO, force_center: [1, 2, 3], force_size: [20, 20, 20] },
        "VKORC1_Human",
        ["VKORC1_Human"],
      ),
    ).toBe(false);
  });

  it("is false when there is no site at all", () => {
    expect(siteIsCocrystalOnly(DEMO, "VKORC1_Human", [])).toBe(false);
    expect(siteIsCocrystalOnly(undefined, "VKORC1_Human", ["VKORC1_Human"])).toBe(false);
  });
});
