/**
 * The order the hit table opens in, when the scope or the run behind it changes.
 *
 * `ResultsPage` keeps one `hitSort`. It used to survive a switch to a different
 * scope or run, so a table could open already sorted the way the user had left
 * the previous one: worst-first on a table whose score column runs the other way
 * (a Vina kcal/mol energy is better when lower, GNINA's CNN pK when higher), or
 * on ligand efficiency on a run where nothing tracks size. Only a render can show
 * this: the sort lives in the page and the rows arrive from the API.
 *
 * Fixtures, and why they are shaped this way:
 * - The direction tests (scope, run, latest) carry NO heavy-atom counts, so the
 *   measured-bias default cannot apply and cannot confound them. Table B is the
 *   GNINA table, in pK-descending order (best first, as the API sends it), so
 *   an ascending score sort would reverse it: a stale sort is visible, and the
 *   "fixture" test below pins that, so these tests cannot go green on two tables
 *   whose orders happen to coincide.
 * - BIG: 4 rows, heavy atoms 36/28/20/12 against scores -10.5/-9.0/-7.5/-6.0:
 *   Pearson r = -1.0, so the measured-bias default is ON (ligand efficiency).
 * - FLAT: 4 rows, heavy atoms 12/20/28/36 against scores -8.0/-6.0/-9.0/-7.0:
 *   Pearson r = 0.0, so the default is OFF. r computed by hand with `python -I`;
 *   the threshold is STRONG_BIAS_R = -0.5.
 *
 * Mutations these tests are written to catch (see the task report): remove the
 * reset block in `loadExportTable` and the five reset tests go red; reset on
 * every successful load instead of on a change of table and the two "reload"
 * controls go red while the reset tests stay green.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ResultsPage } from "./ResultsPage";
import { api, type ResultsCapabilities } from "../api";
import {
  CNN_AFFINITY_COLUMN,
  HEAVY_ATOM_COLUMN,
  LIGAND_EFFICIENCY_COLUMN,
  SCORE_COLUMN,
  SCORING_ENGINE_COLUMN,
} from "../derivedColumns";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      resultsCapabilities: vi.fn(),
      runs: vi.fn(),
      resultsExport: vi.fn(),
      listPoses: vi.fn(),
      resultsPlip: vi.fn(),
      resultsAdmet: vi.fn(),
      resultsOverview: vi.fn(),
      runNotes: vi.fn(),
    },
  };
});

// One stable object: a fresh one per call would hand every effect new dependencies.
vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  const state = {
    stationId: "demo",
    tierHint: "pro",
    tierKnown: true,
    noteServerTier: () => undefined,
    jobRun: null,
  };
  return { ...real, useAppState: () => state };
});

type Row = Record<string, unknown>;
type ExportOpts = Parameters<typeof api.resultsExport>[1];
type ExportReply = Awaited<ReturnType<typeof api.resultsExport>>;

const vinaRow = (id: string, score: number): Row => ({
  Ligand_ID: id,
  Target: "T",
  [SCORE_COLUMN]: score,
  [SCORING_ENGINE_COLUMN]: "vina",
});

const gninaRow = (id: string, pk: number): Row => ({
  Ligand_ID: id,
  Target: "T",
  [SCORE_COLUMN]: pk,
  [CNN_AFFINITY_COLUMN]: pk,
  [SCORING_ENGINE_COLUMN]: "gnina",
});

const sizedRow = (id: string, score: number, heavyAtoms: number): Row => ({
  ...vinaRow(id, score),
  [HEAVY_ATOM_COLUMN]: heavyAtoms,
  [LIGAND_EFFICIENCY_COLUMN]: Math.round((-score / heavyAtoms) * 1000) / 1000,
});

// Vina kcal/mol: the API sends best (most negative) first.
const VINA = [vinaRow("VINA-1", -9.1), vinaRow("VINA-2", -8.0), vinaRow("VINA-3", -7.2)];
const VINAB = [vinaRow("VINAB-1", -9.1), vinaRow("VINAB-2", -8.0), vinaRow("VINAB-3", -7.2)];
// GNINA pK in the score column: the API sends best (highest) first.
const GNINA = [gninaRow("GNINA-1", 8.1), gninaRow("GNINA-2", 7.0), gninaRow("GNINA-3", 5.9)];
// r = -1.0: the score order is a size order, so the page opens on ligand efficiency.
const BIG = [
  sizedRow("BIG-1", -10.5, 36),
  sizedRow("BIG-2", -9.0, 28),
  sizedRow("BIG-3", -7.5, 20),
  sizedRow("BIG-4", -6.0, 12),
];
// r = 0.0: nothing tracks size, so the page opens on the API order.
const FLAT = [
  sizedRow("FLAT-1", -8.0, 12),
  sizedRow("FLAT-2", -6.0, 20),
  sizedRow("FLAT-3", -9.0, 28),
  sizedRow("FLAT-4", -7.0, 36),
];

const TABLES: Record<string, Row[]> = {
  "r-vina": VINA,
  "r-vinab": VINAB,
  "r-gnina": GNINA,
  "r-big": BIG,
  "r-flat": FLAT,
};

const idsOf = (rows: Row[]) => rows.map((r) => String(r.Ligand_ID));
const ascByScore = (rows: Row[]) =>
  idsOf([...rows].sort((a, b) => Number(a[SCORE_COLUMN]) - Number(b[SCORE_COLUMN])));

/** What the mocked API will answer; reset before each test. */
const world: { latestRun: string; comparableRun: string | null; vinaExtra: Row[] } = {
  latestRun: "r-vinab",
  comparableRun: null,
  vinaExtra: [],
};

function reply(opts: ExportOpts): ExportReply {
  const scope = opts?.view_scope ?? "comparable";
  const runId =
    scope === "selected"
      ? (opts?.selected_run_id ?? null)
      : scope === "latest"
        ? world.latestRun
        : scope === "comparable"
          ? world.comparableRun
          : null;
  const base = runId === null ? VINA : (TABLES[runId] ?? []);
  // A reload that brings a new compound is how a test knows the reply has landed.
  const extra =
    base === VINA
      ? [...world.vinaExtra, ...(opts?.limit === 5000 ? [vinaRow("VINA-5", -6.5)] : [])]
      : [];
  const rows = [...base, ...extra];
  return {
    total: rows.length,
    offset: 0,
    limit: rows.length,
    columns: rows.length ? Object.keys(rows[0]) : [],
    rows,
    view_scope: scope,
    selected_run_id: opts?.selected_run_id ?? null,
    scoped_run_id: runId,
  };
}

const CAPS: ResultsCapabilities = {
  tier: "pro",
  large_export_row_threshold: 100000,
  features: {
    admet: false,
    plip: false,
    run_compare: false,
    pdf: false,
    excel: false,
    methods: false,
    structure_viewer: false,
    team_workspace: false,
    gnina: true,
  },
};

beforeEach(() => {
  world.latestRun = "r-vinab";
  world.comparableRun = null;
  world.vinaExtra = [];
  vi.mocked(api.resultsCapabilities).mockResolvedValue(CAPS);
  vi.mocked(api.runs).mockResolvedValue({
    runs: Object.keys(TABLES).map((run_id) => ({ run_id, status: "completed" })),
  });
  vi.mocked(api.resultsExport).mockImplementation(async (_stationId, opts) => reply(opts));
  // No pose targets: a non-empty list mounts the 3D viewer, which jsdom cannot load.
  vi.mocked(api.listPoses).mockResolvedValue({ targets: [] });
  vi.mocked(api.resultsPlip).mockResolvedValue({ total: 0, rows: [], plip_enabled: false });
  vi.mocked(api.resultsAdmet).mockResolvedValue({ total: 0, rows: [] });
  vi.mocked(api.resultsOverview).mockReturnValue(new Promise<never>(() => undefined));
  // The page fetches run notes for the selected / latest / single run on screen; left
  // unmocked that is a real fetch from jsdom, and a failure paints a warning banner.
  vi.mocked(api.runNotes).mockReturnValue(new Promise<never>(() => undefined));
});

function renderPage(path = "/results") {
  render(
    <MemoryRouter initialEntries={[path]}>
      <ResultsPage />
    </MemoryRouter>,
  );
}

type User = ReturnType<typeof userEvent.setup>;

async function openHits(user: User) {
  await user.click(screen.getByRole("button", { name: "Hits" }));
}

const scoreHeader = () => screen.getByRole("columnheader", { name: /Docking score \(kcal\/mol\)/ });
const leHeader = () =>
  screen.getByRole("columnheader", { name: /Ligand efficiency \(score-derived\)/ });
const scoreSort = () => scoreHeader().getAttribute("aria-sort");
const leSort = () => leHeader().getAttribute("aria-sort");

/** The ligand ids of the hit table, top to bottom. */
function order(): string[] {
  const table = scoreHeader().closest("table")!;
  const body = within(table).getAllByRole("rowgroup")[1];
  return within(body)
    .getAllByRole("row")
    .map((row) => within(row).getAllByRole("cell")[0].textContent ?? "");
}

describe("the order the hit table opens in", () => {
  it("fixture: an ascending score sort would reorder the GNINA table", () => {
    // If these were equal, the reset tests below could pass on a stale sort.
    expect(ascByScore(GNINA)).not.toEqual(idsOf(GNINA));
    expect(ascByScore(FLAT)).not.toEqual(idsOf(FLAT));
  });

  it("does not carry a score sort chosen on one scope over to another scope", async () => {
    const user = userEvent.setup();
    world.latestRun = "r-gnina";
    renderPage();
    await openHits(user);
    await screen.findByText("VINA-1");

    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");

    await user.selectOptions(screen.getByDisplayValue("Comparable setup"), "latest");
    await screen.findByText("GNINA-1");
    expect(scoreSort()).toBe("none");
    expect(order()).toEqual(["GNINA-1", "GNINA-2", "GNINA-3"]);
  });

  it("does not carry a score sort chosen on one run over to another run", async () => {
    const user = userEvent.setup();
    renderPage("/results?runId=r-vina");
    await openHits(user);
    await screen.findByText("VINA-1");
    const runSelect = await screen.findByDisplayValue("r-vina (completed)");

    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");

    await user.selectOptions(runSelect, "r-gnina");
    await screen.findByText("GNINA-1");
    expect(scoreSort()).toBe("none");
    expect(order()).toEqual(["GNINA-1", "GNINA-2", "GNINA-3"]);
  });

  it("treats the latest view moving onto a new run as a new table", async () => {
    const user = userEvent.setup();
    renderPage();
    await openHits(user);
    await user.selectOptions(await screen.findByDisplayValue("Comparable setup"), "latest");
    await screen.findByText("VINAB-1");

    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");

    // A newer run (GNINA) becomes the latest; Refresh is what the page does when a job ends.
    world.latestRun = "r-gnina";
    await user.click(await screen.findByRole("button", { name: "Refresh" }));
    await screen.findByText("GNINA-1");
    expect(scoreSort()).toBe("none");
    expect(order()).toEqual(["GNINA-1", "GNINA-2", "GNINA-3"]);
  });

  it("decides the measured-bias default again for the new run: off where nothing tracks size", async () => {
    const user = userEvent.setup();
    renderPage("/results?runId=r-big");
    await openHits(user);
    const runSelect = await screen.findByDisplayValue("r-big (completed)");
    // r = -1.0: the page opens on ligand efficiency, with no click.
    await waitFor(() => expect(leSort()).toBe("descending"));
    expect(order()).toEqual(["BIG-4", "BIG-3", "BIG-2", "BIG-1"]);

    await user.selectOptions(runSelect, "r-flat");
    await screen.findByText("FLAT-1");
    // r = 0.0: the API order, not the previous run's ligand-efficiency order.
    expect(leSort()).toBe("none");
    expect(order()).toEqual(["FLAT-1", "FLAT-2", "FLAT-3", "FLAT-4"]);
  });

  it("decides the measured-bias default again for the new run: on where the score tracks size", async () => {
    const user = userEvent.setup();
    renderPage("/results?runId=r-flat");
    await openHits(user);
    const runSelect = await screen.findByDisplayValue("r-flat (completed)");
    await screen.findByText("FLAT-1");

    // The user picks an order on this run ...
    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");
    expect(order()).toEqual(["FLAT-3", "FLAT-1", "FLAT-4", "FLAT-2"]);

    // ... which must not switch off the default for a different run.
    await user.selectOptions(runSelect, "r-big");
    await screen.findByText("BIG-1");
    await waitFor(() => expect(leSort()).toBe("descending"));
    expect(scoreSort()).toBe("none");
    expect(order()).toEqual(["BIG-4", "BIG-3", "BIG-2", "BIG-1"]);
  });

  // Controls: the same table reloading is not a new table.

  it("keeps a sort the user chose when the same table is reloaded", async () => {
    const user = userEvent.setup();
    renderPage();
    await openHits(user);
    await screen.findByText("VINA-1");

    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");

    // A new compound arrives with Refresh; the sort must still apply to it.
    world.vinaExtra = [vinaRow("VINA-4", -8.5)];
    await user.click(await screen.findByRole("button", { name: "Refresh" }));
    await screen.findByText("VINA-4");
    expect(scoreSort()).toBe("ascending");
    expect(order()).toEqual(["VINA-1", "VINA-4", "VINA-2", "VINA-3"]);

    // The row cap is a reload of the same table too.
    await user.click(screen.getByRole("checkbox", { name: /Show all hits/ }));
    await screen.findByText("VINA-5");
    expect(scoreSort()).toBe("ascending");
    expect(order()).toEqual(["VINA-1", "VINA-4", "VINA-2", "VINA-3", "VINA-5"]);
  });

  it("keeps a sort in the comparable view when the runs it spans change", async () => {
    const user = userEvent.setup();
    world.comparableRun = "r-vina";
    renderPage();
    await openHits(user);
    await screen.findByText("VINA-1");

    await user.click(screen.getByRole("button", { name: /Docking score \(kcal\/mol\)/ }));
    expect(scoreSort()).toBe("ascending");

    // A second run joins the comparable set: the reply no longer names one run.
    world.comparableRun = null;
    world.vinaExtra = [vinaRow("VINA-4", -8.5)];
    await user.click(await screen.findByRole("button", { name: "Refresh" }));
    await screen.findByText("VINA-4");
    expect(scoreSort()).toBe("ascending");
    expect(order()).toEqual(["VINA-1", "VINA-4", "VINA-2", "VINA-3"]);
  });
});
