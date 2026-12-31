import { describe, expect, it } from "vitest";
import { webhookUrlProblem } from "./webhookUrl";

describe("webhookUrlProblem", () => {
  it("accepts an empty field and a public https address everywhere", () => {
    for (const customer of [true, false]) {
      expect(webhookUrlProblem("", customer)).toBeNull();
      expect(webhookUrlProblem("  ", customer)).toBeNull();
      expect(webhookUrlProblem("https://hooks.example.com/abc", customer)).toBeNull();
    }
  });

  it("on the customer pack refuses localhost over http, as the server does", () => {
    for (const url of ["http://localhost:9911/hook", "http://127.0.0.1:9911/hook", "http://hooks.example.com/x"]) {
      const problem = webhookUrlProblem(url, true);
      expect(problem).toMatch(/public https/);
      expect(problem).not.toMatch(/except localhost/);
    }
  });

  it("off the customer pack keeps the localhost exception it has always had", () => {
    expect(webhookUrlProblem("http://localhost:9911/hook", false)).toBeNull();
    expect(webhookUrlProblem("http://hooks.example.com/x", false)).toMatch(/except localhost/);
  });

  it("still refuses credentials, other schemes and junk", () => {
    expect(webhookUrlProblem("https://user:pw@hooks.example.com/x", true)).toMatch(/credentials/);
    expect(webhookUrlProblem("ftp://hooks.example.com/x", true)).toMatch(/public https/);
    expect(webhookUrlProblem("ftp://hooks.example.com/x", false)).toMatch(/must use https/);
    expect(webhookUrlProblem("not a url", true)).toBe("Invalid webhook URL.");
  });
});
