/**
 * The guided wizard's first screen, on what a fresh demo project actually holds.
 *
 * `onboarding/resolve mode=demo` runs `load_demo_project`, which writes
 * `config_master.yaml` from `config/default.yaml` and copies a sample *report*
 * pack into `results/`. It writes nothing into `proteins/raw/`, and no clean
 * install ships a 6WV3 file, so after loading the demo the structure is still
 * missing — it arrives in step 2, where pocket detection is called with
 * `download_if_missing`. The screen nevertheless announced "Demo project
 * loaded — structure and sample compounds are ready.", and the step 1 card
 * called the same configuration-only state "Structure ready".
 *
 * `has_targets` cannot tell these apart: it is `bool(active receptors)` read
 * out of the config. `structure_targets` is the server's answer about the
 * files on disk, and these tests pin the rendered sentence against it in both
 * states.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FirstRunPage } from "./FirstRunPage";
import { api, type FirstRunStatus, type MasterConfig } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      firstRunStatus: vi.fn(),
      getConfig: vi.fn(),
      tierComparison: vi.fn(),
      resolveOnboarding: vi.fn(),
    },
  };
});

// One object, not a fresh one per render: the real `reportMissingStation` is a
// `useCallback` (state.tsx) and the real context value a `useMemo`, so a new
// identity each render would re-fire the page's load effect on every render —
// which re-reads the status and bounces the wizard off step 1 before a test can
// read it. That would be the harness differing from the product, not the page.
const APP_STATE = vi.hoisted(() => ({
  stationId: "demo",
  setStationId: vi.fn(),
  tierHint: "academic" as const,
  startTrackedJob: vi.fn(),
  settleJob: vi.fn(),
  jobRun: null,
  savedStationUnlisted: false,
  stationReady: true,
  reportMissingStation: vi.fn(),
}));

vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return {
    ...real,
    useAppState: () => APP_STATE,
  };
});

/** The receptor a fresh demo project holds, as `config/default.yaml` writes it. */
const DEMO_RECEPTOR = {
  active: true,
  pdb_id: "6WV3",
  chain: "A",
  flexible_residues: ["A:217", "A:276", "A:269", "A:272"],
  native_ligand_resname: "SWF",
  padding: 6.0,
};

const DEMO_MASTER = {
  receptors: { VKORC1_Human: DEMO_RECEPTOR },
  ligands: {
    warfarin_S: { active: true, smiles: "CC(=O)C[C@@H](c1ccccc1)C2=C(c3ccccc3OC2=O)O" },
    aspirin: { active: true, smiles: "CC(=O)OC1=CC=CC=C1C(=O)O" },
  },
} as unknown as MasterConfig;

const EMPTY_MASTER = { receptors: {}, ligands: {} } as unknown as MasterConfig;

function status(overrides: Partial<FirstRunStatus> = {}): FirstRunStatus {
  return {
    station_id: "demo",
    completed: false,
    skipped: false,
    completed_at: null,
    skipped_at: null,
    prompt_eligible: true,
    suggested_step: 1,
    has_targets: false,
    has_binding_site: false,
    binding_site_targets: [],
    structure_targets: [],
    has_ligands: false,
    ligand_count: 0,
    has_results: false,
    can_redock: false,
    primary_target: null,
    wizard_pending: true,
    ...overrides,
  };
}

/** The status a station is in once the demo config is written: config, no PDB. */
function demoLoaded(overrides: Partial<FirstRunStatus> = {}): FirstRunStatus {
  return status({
    suggested_step: 2,
    has_targets: true,
    has_ligands: true,
    ligand_count: 2,
    can_redock: true,
    primary_target: "VKORC1_Human",
    wizard_pending: false,
    ...overrides,
  });
}

function mountWizard() {
  vi.mocked(api.tierComparison).mockResolvedValue({ upgrade_url: "" } as never);
  render(
    <MemoryRouter>
      <FirstRunPage />
    </MemoryRouter>,
  );
}

/**
 * Press "Use the example" on an unresolved station and return the screen the
 * user is then looking at. `after` is what the server reports once the demo
 * config is written — the only thing that differs between the two states.
 */
async function loadTheExample(after: FirstRunStatus) {
  vi.mocked(api.firstRunStatus)
    .mockResolvedValueOnce(status())
    .mockResolvedValue(after);
  vi.mocked(api.getConfig)
    .mockResolvedValueOnce({ station_id: "demo", master: EMPTY_MASTER })
    .mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });
  vi.mocked(api.resolveOnboarding).mockResolvedValue({
    ok: true,
    mode: "demo",
    station_id: "demo",
    created_station: false,
    master: DEMO_MASTER,
  } as never);

  mountWizard();
  await screen.findByRole("button", { name: "Use the example" });
  await userEvent.click(screen.getByRole("button", { name: "Use the example" }));
  await waitFor(() => expect(api.resolveOnboarding).toHaveBeenCalled());
}

/** Open step 1 on a station whose status the server already reports as `st`. */
async function openStepOne(st: FirstRunStatus) {
  vi.mocked(api.firstRunStatus).mockResolvedValue(st);
  vi.mocked(api.getConfig).mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });

  mountWizard();
  await waitFor(() => expect(api.getConfig).toHaveBeenCalled());
  if (!screen.queryByRole("heading", { name: /Choose a protein structure/i })) {
    await userEvent.click(screen.getByRole("button", { name: "Demo / structure" }));
  }
  await screen.findByRole("heading", { name: /Choose a protein structure/i });
}

describe("the demo project's first screen", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("does not tell a new user the structure is ready when no file is on disk", async () => {
    await loadTheExample(demoLoaded({ structure_targets: [] }));

    // The defect, in the user's own words.
    expect(screen.queryByText(/structure and sample compounds are ready/i)).toBeNull();
    // And what is true instead: the compounds are config, the structure is not
    // here, and step 2 is where it arrives.
    const note = await screen.findByText(/No structure file is on this machine yet/i);
    expect(note.textContent).toMatch(/sample compounds are configured/i);
    expect(note.textContent).toMatch(/step 2 downloads 6WV3/i);
  });

  it("says the structure is here when the file already is", async () => {
    // A station reused from an earlier demo run has 6WV3 staged already; the
    // message must not then claim it still has to be fetched.
    await loadTheExample(
      demoLoaded({
        structure_targets: ["VKORC1_Human"],
        has_binding_site: true,
        binding_site_targets: ["VKORC1_Human"],
        suggested_step: 3,
      }),
    );

    const note = await screen.findByText(/6WV3 structure file is already on this machine/i);
    expect(note.textContent).toMatch(/Demo project loaded/i);
    expect(screen.queryByText(/No structure file is on this machine yet/i)).toBeNull();
  });

  it("step 1 calls a configured target configured, not a ready structure", async () => {
    await openStepOne(demoLoaded({ structure_targets: [] }));

    expect(screen.queryByText(/Structure ready/i)).toBeNull();
    expect(
      screen.getByText(/Target configured \(VKORC1_Human\) — its structure file is downloaded in step 2\./),
    ).toBeTruthy();
  });

  it("step 1 says the structure is ready once the file is on disk", async () => {
    await openStepOne(
      demoLoaded({
        structure_targets: ["VKORC1_Human"],
        has_binding_site: true,
        binding_site_targets: ["VKORC1_Human"],
        suggested_step: 3,
      }),
    );

    expect(screen.getByText(/Structure ready \(VKORC1_Human\)\./)).toBeTruthy();
    expect(screen.queryByText(/its structure file is downloaded in step 2/i)).toBeNull();
  });

  it("promises nothing about the file when the API does not report one way", async () => {
    // `structure_targets` is absent from an older API. Neither sentence may be
    // asserted then — the old screen asserted the optimistic one.
    const older = demoLoaded();
    delete (older as { structure_targets?: string[] }).structure_targets;
    await openStepOne(older);

    expect(screen.queryByText(/Structure ready/i)).toBeNull();
    expect(screen.queryByText(/its structure file is downloaded in step 2/i)).toBeNull();
    expect(screen.getByText(/Target configured \(VKORC1_Human\)\./)).toBeTruthy();
  });
});
