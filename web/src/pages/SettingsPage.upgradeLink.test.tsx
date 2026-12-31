/**
 * The upgrade call to action must name the tier above the one you are on (tier test 8.02).
 * On a Pro licence the plan table offered "Upgrade to Pro — contact sales", and on Enterprise
 * it offered the same thing: the link was rendered unconditionally.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { SettingsPage } from "./SettingsPage";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      tierComparison: vi.fn().mockResolvedValue({ rows: [], upgrade_url: "mailto:sales@example.test" }),
    },
  };
});

let tier = "pro";
vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return {
    ...real,
    useAppState: () => ({
      stationId: "demo",
      tierHint: tier,
      switchApiKey: vi.fn(),
      signOut: vi.fn(),
    }),
  };
});

async function openPlans(onTier: string) {
  tier = onTier;
  render(
    <MemoryRouter>
      <SettingsPage />
    </MemoryRouter>,
  );
  const show = screen.queryByRole("button", { name: /show tier comparison/i });
  if (show) await userEvent.click(show);
  await waitFor(() => expect(screen.getByText(/compare plans/i)).toBeTruthy());
}

describe("the upgrade link in the plan comparison", () => {
  it("offers Enterprise to a Pro licence, not Pro again", async () => {
    await openPlans("pro");
    const link = screen.getByRole("link", { name: /upgrade to/i });
    expect(link.textContent).toMatch(/Upgrade to Enterprise/);
    expect(link.textContent).not.toMatch(/Upgrade to Pro/);
    expect(link.getAttribute("href")).toBe("mailto:sales@example.test");
  });

  it("offers nothing to an Enterprise licence", async () => {
    await openPlans("enterprise");
    expect(screen.queryByRole("link", { name: /upgrade to/i })).toBeNull();
  });

  it("still offers Pro to an Academic licence", async () => {
    await openPlans("academic");
    expect(screen.getByRole("link", { name: /upgrade to/i }).textContent).toMatch(/Upgrade to Pro/);
  });
});
