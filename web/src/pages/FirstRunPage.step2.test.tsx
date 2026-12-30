/**
 * Step 2 of the guided wizard, on the state a fresh demo project is in.
 *
 * The shipped demo is VKORC1_Human / 6WV3 with `native_ligand_resname: SWF`
 * and nothing else: no typed box, no applied pocket. `resolve_docking_box`
 * places the search box on that co-crystal ligand and the dry run passes, but
 * the wizard used to read "no binding site" and leave Continue disabled — on
 * the only structure the product ships, with its one other control (fpocket)
 * returning boxes 6WV3 is too small to allow.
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
      detectPockets: vi.fn(),
    },
  };
});

/**
 * One object, not a fresh one per render.
 *
 * `useAppState` is a context read in the real app, so its value is stable
 * between renders. A mock that builds a new object each call gives
 * `reportMissingStation` a new identity every render, and the effect that
 * holds it in its dependency array — the one that calls `refresh()` on mount
 * — then re-runs on every render. That turns the first-run status into
 * something the page re-reads continuously, which the real page does not do,
 * and it hides any bug whose symptom is a status that goes stale.
 */
const appState = vi.hoisted(() => ({
  stationId: "demo",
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
  return {
    ...real,
    useAppState: () => appState,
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

function status(overrides: Partial<FirstRunStatus> = {}): FirstRunStatus {
  return {
    station_id: "demo",
    completed: false,
    skipped: false,
    completed_at: null,
    skipped_at: null,
    prompt_eligible: true,
    suggested_step: 2,
    has_targets: true,
    has_binding_site: false,
    binding_site_targets: [],
    has_ligands: true,
    ligand_count: 2,
    has_results: false,
    can_redock: true,
    primary_target: "VKORC1_Human",
    wizard_pending: false,
    ...overrides,
  };
}

async function openStepTwo(st: FirstRunStatus) {
  vi.mocked(api.firstRunStatus).mockResolvedValue(st);
  vi.mocked(api.getConfig).mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });
  vi.mocked(api.tierComparison).mockResolvedValue({ upgrade_url: "" } as never);

  render(
    <MemoryRouter>
      <FirstRunPage />
    </MemoryRouter>,
  );
  await waitFor(() => expect(api.getConfig).toHaveBeenCalled());
  // With a site and ligands the wizard opens past step 2, which is the point;
  // step back into it to read the screen a stuck user was looking at.
  if (!screen.queryByRole("heading", { name: /Choose the binding area/i })) {
    await userEvent.click(screen.getByRole("button", { name: "Binding area" }));
  }
  await screen.findByRole("heading", { name: /Choose the binding area/i });
}

function continueButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Continue" }) as HTMLButtonElement;
}

describe("guided wizard, step 2", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lets a fresh demo project continue, because its site is a co-crystal ligand", async () => {
    await openStepTwo(
      status({ has_binding_site: true, binding_site_targets: ["VKORC1_Human"] }),
    );

    expect(continueButton()).not.toBeDisabled();
    // The page already named the bound molecule while refusing to continue on
    // it; that line and the disabled button were the contradiction.
    expect(screen.getByText(/Search box from the bound molecule SWF\./)).toBeTruthy();
    // And it now says why no pocket is needed.
    expect(
      screen.getByText(/an observed site, not a prediction/i),
    ).toBeTruthy();
  });

  it("reaches Dock now, which the same flag gates", async () => {
    // The guide opens past step 2 once the site counts, and "Dock now" is
    // disabled on `!focusedHasSite` exactly as Continue is. Without both, the
    // demo user has a wizard they can enter and not finish.
    vi.mocked(api.firstRunStatus).mockResolvedValue(
      status({ has_binding_site: true, binding_site_targets: ["VKORC1_Human"] }),
    );
    vi.mocked(api.getConfig).mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });
    vi.mocked(api.tierComparison).mockResolvedValue({ upgrade_url: "" } as never);

    render(
      <MemoryRouter>
        <FirstRunPage />
      </MemoryRouter>,
    );
    await screen.findByRole("heading", { name: /Review & dock/i });
    expect(screen.getByRole("button", { name: "Dock now" })).not.toBeDisabled();
  });

  it("enables Continue once the structure is on disk, with no page reload", async () => {
    // The state above is the one a fresh demo project is NOT in. `config/default.yaml`
    // names SWF, but the PDB is downloaded by this very button, and until it lands
    // the server cannot confirm the residue — so the status opens with
    // `binding_site_targets: []`. That is the screen the professor meets, and the
    // other tests in this file skip it by starting from the populated status.
    const beforeDownload = status({ has_binding_site: false, binding_site_targets: [] });
    const afterDownload = status({
      has_binding_site: true,
      binding_site_targets: ["VKORC1_Human"],
    });

    vi.mocked(api.firstRunStatus).mockResolvedValue(beforeDownload);
    vi.mocked(api.getConfig).mockResolvedValue({ station_id: "demo", master: DEMO_MASTER });
    vi.mocked(api.tierComparison).mockResolvedValue({ upgrade_url: "" } as never);
    vi.mocked(api.detectPockets).mockImplementation((async () => {
      // `download_if_missing: true` put 6WV3 on disk; from here the server sees SWF.
      vi.mocked(api.firstRunStatus).mockResolvedValue(afterDownload);
      return {
        pockets: [{ pocket_id: 1, score: 0.81, method: "fpocket" }],
        recommended_pocket_id: 1,
      };
    }) as never);

    render(
      <MemoryRouter>
        <FirstRunPage />
      </MemoryRouter>,
    );
    await waitFor(() => expect(api.getConfig).toHaveBeenCalled());
    await screen.findByRole("heading", { name: /Choose the binding area/i });

    // Nothing is downloaded yet, so refusing to continue is correct here.
    expect(continueButton()).toBeDisabled();

    const readsBefore = vi.mocked(api.firstRunStatus).mock.calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Find the binding area" }));

    // The fix itself: the download changed what the server can answer, so the
    // page has to ask again. Asserted on the call count as well as the button,
    // because a page that happens to re-render for some other reason can enable
    // the button without this having been true.
    expect(vi.mocked(api.firstRunStatus).mock.calls.length).toBeGreaterThan(readsBefore);

    // Every pocket 6WV3 yields is larger than the 28 A limit, so applying one is
    // not a way out. If this button stays disabled the guided path is a dead end
    // that only a page reload escapes.
    await waitFor(() => expect(continueButton()).not.toBeDisabled());
  });

  it("still blocks a target with no site at all", async () => {
    await openStepTwo(status({ has_binding_site: false, binding_site_targets: [] }));

    const button = continueButton();
    expect(button).toBeDisabled();
    expect(button.getAttribute("title")).toMatch(/Find a binding site first/i);
  });
});
