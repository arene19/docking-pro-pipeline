import { describe, expect, it } from "vitest";
import { affinityCaption } from "./ResultsOverviewPanel";

describe("affinityCaption", () => {
  it("says lower is stronger for an energy score", () => {
    expect(affinityCaption(false)).toContain("lower / more negative = stronger");
    expect(affinityCaption(undefined)).toContain("lower / more negative = stronger");
  });
  it("says higher is stronger for a GNINA pK score", () => {
    expect(affinityCaption(true)).toContain("higher = stronger");
    expect(affinityCaption(true)).not.toContain("lower");
  });
});
