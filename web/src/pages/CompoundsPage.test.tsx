/**
 * The compound-shaped view: one row per compound with every run behind it, and
 * a decision log that shows its own history rather than only the latest call.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CompoundsPage } from "./CompoundsPage";
import { api, type CompoundDetail, type CompoundSearch } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      compoundRegistryMeta: vi.fn(),
      compounds: vi.fn(),
      compound: vi.fn(),
      recordCompoundDecisions: vi.fn(),
      backfillCompounds: vi.fn(),
    },
  };
});

vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return { ...real, useAppState: () => ({ stationId: "demo" }) };
});

const KEY = "BSYNRYMUTXBXSQ-UHFFFAOYSA-N";

const SEARCH: CompoundSearch = {
  station_id: "demo",
  query: "",
  matched_as: "all",
  total: 1,
  limit: 100,
  offset: 0,
  registry_present: true,
  compounds: [
    {
      inchikey: KEY,
      skeleton: "BSYNRYMUTXBXSQ",
      canonical_smiles: "CC(=O)Oc1ccccc1C(=O)O",
      normalisation: "largest_organic_fragment+uncharge+rdkit_canonical+std_inchikey/v1",
      first_seen_at: "2026-03-01T10:00:00+00:00",
      last_seen_at: "2026-06-01T10:00:00+00:00",
      properties: { mw: 180.16 },
      run_count: 3,
      target_count: 2,
      best_score: -8.42,
      ligand_names: ["ASP-001"],
      best_per_target: [
        { target: "COX1", best_score: -8.42, run_id: "run-2" },
        { target: "COX2", best_score: -6.8, run_id: "run-3" },
      ],
      current_decision: { state: "rejected", reason: "hydrolyses", decided_by: "a@b.c" },
    },
  ],
};

const DETAIL: CompoundDetail = {
  ...SEARCH.compounds[0],
  runs: [
    {
      run_id: "run-2",
      target: "COX1",
      ligand_name: "ASP-001",
      score: -8.42,
      cnn_affinity: null,
      pose_path: null,
      recorded_at: "2026-06-01T10:00:00+00:00",
    },
  ],
  decision_history: [
    {
      id: 1,
      state: "shortlisted",
      reason: "clean pose",
      decided_by: "march@lab.test",
      decided_at: "2026-03-02T09:00:00+00:00",
    },
    {
      id: 2,
      state: "rejected",
      reason: "hydrolyses",
      decided_by: "april@lab.test",
      decided_at: "2026-04-02T09:00:00+00:00",
    },
  ],
  related_by_skeleton: [],
  identity_caveat: "An InChIKey match means the same parent structure.",
};

const META = {
  decision_states: ["untriaged", "shortlisted", "ordered", "rejected"],
  identity_caveat: "An InChIKey match means the same parent structure, not the same species.",
  cross_run_view_enabled: true,
  seen_before_enabled: true,
  eln_push_enabled: false,
  tier: "pro",
};

describe("Compounds page", () => {
  beforeEach(() => {
    vi.mocked(api.compoundRegistryMeta).mockResolvedValue(META);
    vi.mocked(api.compounds).mockResolvedValue(SEARCH);
    vi.mocked(api.compound).mockResolvedValue(DETAIL);
    vi.mocked(api.recordCompoundDecisions).mockResolvedValue({
      station_id: "demo",
      recorded: 1,
      decisions: [],
    });
  });

  it("shows one row per compound with its runs, best per target and decision", async () => {
    render(<CompoundsPage />);
    expect(await screen.findByText("1 compound(s)")).toBeInTheDocument();
    const row = screen.getByText("ASP-001").closest("tr")!;
    expect(within(row).getByText("3")).toBeInTheDocument();
    expect(within(row).getByText("-8.42")).toBeInTheDocument();
    expect(within(row).getByText("COX1: -8.42; COX2: -6.80")).toBeInTheDocument();
    expect(within(row).getByText("Rejected")).toBeInTheDocument();
  });

  it("states the identity caveat on the page itself, not only in the export", async () => {
    render(<CompoundsPage />);
    expect(await screen.findByText(/not the same species/)).toBeInTheDocument();
  });

  it("shows the whole decision history, oldest first", async () => {
    render(<CompoundsPage />);
    await screen.findByText("1 compound(s)");
    await userEvent.click(screen.getByText(KEY));

    const detail = await screen.findByTestId("compound-detail");
    const entries = within(detail).getAllByRole("listitem");
    expect(entries[0]).toHaveTextContent("Shortlisted");
    expect(entries[0]).toHaveTextContent("march@lab.test");
    expect(entries[0]).toHaveTextContent("clean pose");
    expect(entries[1]).toHaveTextContent("Rejected");
    expect(within(detail).getByText(/append-only/)).toBeInTheDocument();
  });

  it("applies one decision to a selection in bulk", async () => {
    render(<CompoundsPage />);
    await screen.findByText("1 compound(s)");
    await userEvent.click(screen.getByLabelText(`Select ${KEY}`));
    await userEvent.type(screen.getByPlaceholderText(/order for assay/), "assay batch 3");
    await userEvent.selectOptions(screen.getByLabelText("Decision"), "shortlisted");
    await userEvent.click(screen.getByText("Apply to 1 selected"));

    await waitFor(() =>
      expect(api.recordCompoundDecisions).toHaveBeenCalledWith("demo", {
        inchikeys: [KEY],
        state: "shortlisted",
        reason: "assay batch 3",
      }),
    );
    expect(await screen.findByText(/Earlier decisions are kept/)).toBeInTheDocument();
  });

  it("offers the upgrade note, not a broken page, when the tier has no registry", async () => {
    vi.mocked(api.compoundRegistryMeta).mockResolvedValue({
      ...META,
      cross_run_view_enabled: false,
      tier: "academic",
    });
    render(<CompoundsPage />);
    expect(await screen.findByText(/part of Arene Docking Pro/)).toBeInTheDocument();
    expect(screen.getByText(/stays available on every/)).toBeInTheDocument();
  });

  it("points at the backfill when nothing is indexed yet", async () => {
    vi.mocked(api.compounds).mockResolvedValue({
      ...SEARCH,
      total: 0,
      compounds: [],
      registry_present: false,
    });
    render(<CompoundsPage />);
    expect(await screen.findByText(/Index existing runs/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing indexed yet/)).toBeInTheDocument();
  });
});
