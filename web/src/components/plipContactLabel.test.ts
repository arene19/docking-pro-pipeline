import { describe, expect, it } from "vitest";
import { CONTACT_FIELDS } from "./PlipDetailCard";

describe("PLIP contact labels", () => {
  it("does not call a distance-detected contact a confirmed H-bond (KNOWN-PROBLEMS #3)", () => {
    const labels = CONTACT_FIELDS.map(([label]) => label);
    expect(labels).toContain("H-bond candidate (donor–acceptor ≤ 4.1 Å)");
    expect(labels).not.toContain("H-bond");
  });
});
