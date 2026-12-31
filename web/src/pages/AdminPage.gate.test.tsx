/**
 * What a Pro install is told when it opens /app/admin (tier test 8.17). The gate page named
 * "the Enterprise desktop shortcut / license" — a Docker customer pack has no shortcut.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { AdminPage } from "./AdminPage";

let tier = "pro";
vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return { ...real, useAppState: () => ({ stationId: "demo", tierHint: tier }) };
});

describe("the Admin gate page below Enterprise", () => {
  it("asks for an Enterprise license, not a desktop shortcut", () => {
    tier = "pro";
    render(
      <MemoryRouter>
        <AdminPage />
      </MemoryRouter>,
    );
    const hero = screen.getByText(/Enterprise Admin/i);
    expect(hero.textContent).toMatch(/requires an Enterprise license/i);
    expect(hero.textContent).not.toMatch(/desktop shortcut/i);
    expect(screen.getByText(/Server tier is/i).textContent).toMatch(/pro/);
  });
});
