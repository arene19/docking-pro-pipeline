/**
 * What happens when the project this install had open is no longer there.
 *
 * A fresh install that inherits an old `arene_station_id` - the first launch
 * after a reinstall, or a copied data folder - used to land on "The saved
 * project <name> is missing" on every tab, with no way past it but the
 * Projects page. The id is now dropped as soon as the server says it is
 * unknown, so the app falls back to its ordinary empty state, and the fact
 * that a project went missing is said once, in a notice the user can dismiss.
 *
 * Both halves are tested here, because dropping the block without keeping the
 * message would leave a customer whose project really has gone with nothing
 * that says so.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MissingSavedStationNotice, NoStationCard } from "./NoStationNotice";
import { api } from "../api";
import { AppProvider, useAppState } from "../state";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      clientConfig: vi.fn(),
      listStations: vi.fn(),
      getStation: vi.fn(),
      activeJob: vi.fn(),
    },
  };
});

const SAVED = "acme-target-2024";

function Probe() {
  const { stationId, stationReady } = useAppState();
  return (
    <div>
      <span data-testid="station-id">{stationId ?? "(none)"}</span>
      <span data-testid="station-ready">{stationReady ? "ready" : "checking"}</span>
      <MissingSavedStationNotice />
      {/* What every tab renders when no project is open. */}
      <NoStationCard />
    </div>
  );
}

function mount() {
  return render(
    <MemoryRouter>
      <AppProvider>
        <Probe />
      </AppProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  localStorage.clear();
  vi.mocked(api.clientConfig).mockResolvedValue({
    tier: "academic",
    version: "1.0.6",
  } as Awaited<ReturnType<typeof api.clientConfig>>);
  vi.mocked(api.activeJob).mockResolvedValue({ job: null } as Awaited<
    ReturnType<typeof api.activeJob>
  >);
});

function serverHasForgotten(id: string) {
  vi.mocked(api.listStations).mockResolvedValue({ stations: [] } as Awaited<
    ReturnType<typeof api.listStations>
  >);
  vi.mocked(api.getStation).mockRejectedValue(new Error("Station not found"));
  localStorage.setItem("arene_station_id", id);
}

describe("a saved project the server no longer lists", () => {
  it("is dropped, so the app falls back to its normal empty state", async () => {
    serverHasForgotten(SAVED);
    mount();

    await waitFor(() => expect(screen.getByTestId("station-ready")).toHaveTextContent("ready"));
    expect(localStorage.getItem("arene_station_id")).toBeNull();
    expect(screen.getByTestId("station-id")).toHaveTextContent("(none)");
    // The tabs read as "no project open", not as an error they cannot leave.
    expect(screen.getByText("Select a station first.")).toBeInTheDocument();
  });

  it("is still reported, once, as a notice the user can dismiss", async () => {
    serverHasForgotten(SAVED);
    mount();

    const notice = await screen.findByTestId("missing-saved-station");
    expect(notice).toHaveTextContent(SAVED);
    expect(notice).toHaveTextContent(/no longer on this computer/);
    expect(screen.getByRole("link", { name: "Projects" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByTestId("missing-saved-station")).not.toBeInTheDocument();
    // Dismissing it leaves the app where it already was: empty, and usable.
    expect(screen.getByText("Select a station first.")).toBeInTheDocument();
  });

  it("is said in one place, not on every tab", async () => {
    serverHasForgotten(SAVED);
    mount();

    await screen.findByTestId("missing-saved-station");
    expect(screen.getAllByText(SAVED, { exact: false })).toHaveLength(1);
    // The shared per-tab sentence carries none of it.
    expect(screen.getByText("Select a station first.")).toBeInTheDocument();
  });
});

describe("a saved project that is still there", () => {
  it("is kept, and nothing is said about it", async () => {
    vi.mocked(api.listStations).mockResolvedValue({
      stations: [{ id: SAVED, name: "ACME target" }],
    } as Awaited<ReturnType<typeof api.listStations>>);
    localStorage.setItem("arene_station_id", SAVED);
    mount();

    await waitFor(() => expect(screen.getByTestId("station-ready")).toHaveTextContent("ready"));
    expect(screen.getByTestId("station-id")).toHaveTextContent(SAVED);
    expect(screen.queryByTestId("missing-saved-station")).not.toBeInTheDocument();
    expect(api.getStation).not.toHaveBeenCalled();
  });
});

describe("a saved project this login may not open", () => {
  it("says so on the tabs, because the project has not gone anywhere", async () => {
    vi.mocked(api.listStations).mockResolvedValue({ stations: [] } as Awaited<
      ReturnType<typeof api.listStations>
    >);
    vi.mocked(api.getStation).mockRejectedValue(new Error("Access denied for this station"));
    localStorage.setItem("arene_station_id", SAVED);
    mount();

    expect(
      await screen.findByText(/not available for this login/),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("missing-saved-station")).not.toBeInTheDocument();
    expect(localStorage.getItem("arene_station_id")).toBeNull();
  });
});
