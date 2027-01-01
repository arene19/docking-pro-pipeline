/** KNOWN-PROBLEMS #88: a project that has gone mid-session must leave a way out. */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { FirstRunPage } from "./FirstRunPage";
import { api } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      firstRunStatus: vi.fn(),
      getConfig: vi.fn(),
      tierComparison: vi.fn(),
      listStations: vi.fn(),
      createStation: vi.fn(),
    },
  };
});

const appState = vi.hoisted(() => ({
  stationId: "",
  setStationId: vi.fn(),
  tierHint: "academic",
  startTrackedJob: vi.fn(),
  settleJob: vi.fn(),
  jobRun: null,
  savedStationUnlisted: false,
  stationReady: true,
  reportMissingStation: vi.fn(),
}));

vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return { ...real, useAppState: () => appState };
});

describe("FirstRunPage with no project", () => {
  vi.mocked(api.tierComparison).mockResolvedValue({} as never);
  vi.mocked(api.listStations).mockResolvedValue({ stations: [] } as never);
  vi.mocked(api.createStation).mockRejectedValue(new Error("Station not found"));
  it("offers a link to Projects when the project has gone mid-session", async () => {
    render(
      <MemoryRouter>
        <FirstRunPage />
      </MemoryRouter>,
    );
    const link = await screen.findByRole("link", { name: "Choose or create a project" });
    expect(link.getAttribute("href")).toBe("/stations");
  });
});
