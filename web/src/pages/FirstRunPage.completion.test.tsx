/**
 * The guided wizard handles a finished job once, however often it is reopened.
 *
 * `jobRun` lives in AppProvider and stays "completed" after the run, but the
 * wizard does not: Layout renders only the matched route, so going to Results
 * unmounts it. The marker that said "this job is done" was a `useRef` inside
 * the page, so each return started with an empty one and repeated the
 * completion work: it re-read the hit table, forced the last step, said
 * "Docking finished" again and, on Pro, POSTed the publication figures again.
 *
 * The marker is module state now, and module state outlives a test, so every
 * test below uses a job id of its own.
 *
 * What a returning visit shows is part of the contract these tests pin: the
 * step the server suggests (4, "Review & dock", once a run exists), no "Docking
 * finished" message, and no step-5 hit table until the user asks for one.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FirstRunPage } from "./FirstRunPage";
import { api, type FirstRunStatus, type MasterConfig } from "../api";
import type { JobRunState } from "../state";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      firstRunStatus: vi.fn(),
      getConfig: vi.fn(),
      tierComparison: vi.fn(),
      resultsExport: vi.fn(),
      runs: vi.fn(),
      runPreflight: vi.fn(),
      listLibraryPresets: vi.fn(),
      publicationFiguresPlan: vi.fn(),
      generatePublicationFigures: vi.fn(),
    },
  };
});

/** One object, not a fresh one per render: see FirstRunPage.step2.test.tsx. */
const appState = vi.hoisted(() => ({
  stationId: "demo",
  setStationId: vi.fn(),
  tierHint: "academic",
  startTrackedJob: vi.fn(),
  settleJob: vi.fn(),
  jobRun: null as JobRunState | null,
  savedStationUnlisted: false,
  stationReady: true,
  reportMissingStation: vi.fn(),
}));

vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return {
    ...real,
    useAppState: () => appState,
  };
});

const DEMO_MASTER = {
  receptors: {
    VKORC1_Human: {
      active: true,
      pdb_id: "6WV3",
      chain: "A",
      native_ligand_resname: "SWF",
      padding: 6.0,
    },
  },
  ligands: {
    warfarin_S: { active: true, smiles: "CC(=O)C[C@@H](c1ccccc1)C2=C(c3ccccc3OC2=O)O" },
    aspirin: { active: true, smiles: "CC(=O)OC1=CC=CC=C1C(=O)O" },
  },
} as unknown as MasterConfig;

/** A project that has already docked: the server suggests step 4. */
function status(): FirstRunStatus {
  return {
    station_id: "demo",
    completed: false,
    skipped: false,
    completed_at: null,
    skipped_at: null,
    prompt_eligible: true,
    suggested_step: 4,
    has_targets: true,
    has_binding_site: true,
    binding_site_targets: ["VKORC1_Human"],
    has_ligands: true,
    ligand_count: 2,
    has_results: true,
    can_redock: true,
    primary_target: "VKORC1_Human",
    wizard_pending: false,
  };
}

function finishedJob(jobId: string, runId: string): JobRunState {
  return {
    jobId,
    stationId: "demo",
    status: "completed",
    pipelineStatus: "",
    runId,
    error: null,
    logs: [],
    busy: false,
    logOffset: 0,
    startedAt: null,
    etaSeconds: null,
    progressLabel: null,
  };
}

/** Every call a visit can reach, answered. Set inside each test: restoreMocks is on. */
function arrange(tier: "academic" | "pro") {
  appState.tierHint = tier;
  vi.mocked(api.firstRunStatus).mockResolvedValue(status());
  vi.mocked(api.getConfig).mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });
  vi.mocked(api.tierComparison).mockResolvedValue({ upgrade_url: "" } as never);
  vi.mocked(api.resultsExport).mockResolvedValue({ rows: [], total: 0 } as never);
  vi.mocked(api.runs).mockResolvedValue({ runs: [] });
  vi.mocked(api.runPreflight).mockResolvedValue({ gnina_available: true } as never);
  vi.mocked(api.listLibraryPresets).mockResolvedValue({ enabled: false, presets: [] } as never);
  vi.mocked(api.publicationFiguresPlan).mockResolvedValue({
    ok: true,
    items: [],
    ready_count: 0,
  });
  vi.mocked(api.generatePublicationFigures).mockResolvedValue({
    ok: true,
    output_dir: "figures",
    files: ["figure_1.png"],
    caption: "A caption.",
    plan: [],
  });
}

function wizard() {
  return (
    <MemoryRouter>
      <FirstRunPage />
    </MemoryRouter>
  );
}

/** The page has read its status and opened on the step the server suggested. */
async function settledOnStepFour() {
  await screen.findByRole("heading", { name: /Review & dock/i });
}

describe("guided wizard, a finished job", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    appState.jobRun = null;
  });

  it("is handled on the first visit and not again on the next (Academic)", async () => {
    arrange("academic");
    appState.jobRun = finishedJob("job-once", "run-once");

    // First visit. These are the controls for the absences asserted below: the
    // message and the step-5 button are both things this page can show.
    const firstVisit = render(wizard());
    await screen.findByText(/Docking finished/);
    await screen.findByRole("button", { name: "Refresh top hits" });
    expect(api.resultsExport).toHaveBeenCalledTimes(1);
    expect(api.resultsExport).toHaveBeenCalledWith(
      "demo",
      expect.objectContaining({ selected_run_id: "run-once" }),
    );
    firstVisit.unmount();

    // Back from Results: a new page instance, the same finished job.
    render(wizard());
    // render() has flushed the effects, so a repeat would already be on record.
    expect(api.resultsExport).toHaveBeenCalledTimes(1);
    // Absence only counts once the page has settled where it will stay.
    await settledOnStepFour();
    expect(screen.queryByText(/Docking finished/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Refresh top hits" })).toBeNull();
    expect(api.resultsExport).toHaveBeenCalledTimes(1);
  });

  it("does not POST the publication figures again on a later visit (Pro)", async () => {
    arrange("pro");
    appState.jobRun = finishedJob("job-pro", "run-pro");

    const firstVisit = render(wizard());
    await screen.findByText(/Docking finished/);
    expect(api.generatePublicationFigures).toHaveBeenCalledTimes(1);
    expect(api.resultsExport).toHaveBeenCalledTimes(1);
    firstVisit.unmount();

    render(wizard());
    expect(api.generatePublicationFigures).toHaveBeenCalledTimes(1);
    expect(api.resultsExport).toHaveBeenCalledTimes(1);
    await settledOnStepFour();
    expect(screen.queryByText(/Docking finished/)).toBeNull();
    expect(api.generatePublicationFigures).toHaveBeenCalledTimes(1);
  });

  it("handles the next job after a revisit", async () => {
    arrange("academic");
    appState.jobRun = finishedJob("job-next-1", "run-next-1");
    const firstVisit = render(wizard());
    await screen.findByText(/Docking finished/);
    firstVisit.unmount();

    appState.jobRun = finishedJob("job-next-2", "run-next-2");
    render(wizard());
    await waitFor(() => expect(api.resultsExport).toHaveBeenCalledTimes(2));
    expect(api.resultsExport).toHaveBeenLastCalledWith(
      "demo",
      expect.objectContaining({ selected_run_id: "run-next-2" }),
    );
    await screen.findByText(/Docking finished/);
  });

  it("handles a new job that finishes while the page stays mounted", async () => {
    arrange("academic");
    appState.jobRun = finishedJob("job-live-1", "run-live-1");
    const view = render(wizard());
    await screen.findByText(/Docking finished/);
    expect(api.resultsExport).toHaveBeenCalledTimes(1);

    // A second run: it is tracked as running, then finishes.
    appState.jobRun = { ...finishedJob("job-live-2", "run-live-2"), status: "running", busy: true };
    view.rerender(wizard());
    appState.jobRun = finishedJob("job-live-2", "run-live-2");
    view.rerender(wizard());

    await waitFor(() => expect(api.resultsExport).toHaveBeenCalledTimes(2));
    expect(api.resultsExport).toHaveBeenLastCalledWith(
      "demo",
      expect.objectContaining({ selected_run_id: "run-live-2" }),
    );
  });

  it("tries again on the next visit when the hit table could not be read", async () => {
    arrange("academic");
    vi.mocked(api.resultsExport).mockRejectedValueOnce(new Error("network down"));
    appState.jobRun = finishedJob("job-retry", "run-retry");

    const firstVisit = render(wizard());
    await waitFor(() => expect(api.resultsExport).toHaveBeenCalledTimes(1));
    // Let the rejection reach the effect's catch, which clears the marker.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    firstVisit.unmount();

    render(wizard());
    expect(api.resultsExport).toHaveBeenCalledTimes(2);
    await screen.findByText(/Docking finished/);
  });
});
