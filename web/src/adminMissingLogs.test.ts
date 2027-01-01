import { describe, expect, it } from "vitest";
import { missingLogWarning } from "./adminMissingLogs";

describe("missingLogWarning", () => {
  it("says nothing when no log is missing", () => {
    expect(missingLogWarning(undefined)).toBeNull();
    expect(missingLogWarning([])).toBeNull();
  });
  it("names the runs whose log has gone", () => {
    expect(missingLogWarning([{ run_id: "run_a" }])).toContain("Audit log missing for 1 run: run_a");
    const many = Array.from({ length: 7 }, (_, i) => ({ run_id: `r${i}` }));
    expect(missingLogWarning(many)).toContain("and 2 more");
  });
});
