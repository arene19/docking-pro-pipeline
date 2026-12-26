/**
 * The card that says "your top 10 is really 1 idea" before anyone orders.
 *
 * These assertions are about what reaches the screen and what the download
 * button asks the server for: the figures, the collapse warning, the tier
 * message on Academic, and the diversity parameters on the CSV request.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ScaffoldDiversityCard } from "./ScaffoldDiversityCard";
import { CLUSTER_ID_COLUMN, SCAFFOLD_COLUMN } from "../diversity";
import { api } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: { ...real.api, downloadReportCsv: vi.fn() },
  };
});

const mockedDownload = vi.mocked(api.downloadReportCsv);

const ANALOGUE_SCAFFOLD = "O=C1CN=C(c2ccccc2)c2ccccc2N1";

function collapsedList(): Record<string, unknown>[] {
  const rows: Record<string, unknown>[] = [];
  for (let i = 0; i < 20; i++) {
    rows.push({
      Ligand_ID: `analogue_${i}`,
      [SCAFFOLD_COLUMN]: ANALOGUE_SCAFFOLD,
      [CLUSTER_ID_COLUMN]: 1,
    });
  }
  rows.push({ Ligand_ID: "other", [SCAFFOLD_COLUMN]: "c1ccccc1", [CLUSTER_ID_COLUMN]: 2 });
  return rows;
}

function renderCard(props: Partial<React.ComponentProps<typeof ScaffoldDiversityCard>> = {}) {
  return render(
    <ScaffoldDiversityCard
      rows={collapsedList()}
      stationId="demo"
      viewScope="comparable"
      selectedRunId=""
      diverseExportEnabled
      upgradeUrl="mailto:sales@example.com"
      {...props}
    />,
  );
}

describe("ScaffoldDiversityCard", () => {
  it("says how many ideas the top of the list really contains", () => {
    renderCard();
    const note = screen.getByTestId("diversity-note");
    expect(note).toHaveTextContent("Your top 10 is really 1 idea");
    expect(note).toHaveTextContent("not a med-chem series definition");
  });

  it("offers the diverse view from the warning, and acts on it", async () => {
    const user = userEvent.setup();
    const onShow = vi.fn();
    renderCard({ onShowDiverseHits: onShow });
    await user.click(screen.getByRole("button", { name: /diverse top-N/i }));
    expect(onShow).toHaveBeenCalledTimes(1);
  });

  it("does not warn when the top of the list is genuinely diverse", () => {
    renderCard({
      rows: [
        { Ligand_ID: "a", [SCAFFOLD_COLUMN]: "c1ccccc1", [CLUSTER_ID_COLUMN]: 1 },
        { Ligand_ID: "b", [SCAFFOLD_COLUMN]: "c1ccncc1", [CLUSTER_ID_COLUMN]: 2 },
        { Ligand_ID: "c", [SCAFFOLD_COLUMN]: ANALOGUE_SCAFFOLD, [CLUSTER_ID_COLUMN]: 3 },
        { Ligand_ID: "d", [SCAFFOLD_COLUMN]: "c1ccc2[nH]ccc2c1", [CLUSTER_ID_COLUMN]: 4 },
      ],
    });
    expect(screen.queryByTestId("diversity-note")).toBeNull();
    expect(screen.getByTestId("diversity-ok")).toHaveTextContent("not dominated by one chemotype");
  });

  it("asks the server for the cluster-aware selection, not the full list", async () => {
    const user = userEvent.setup();
    mockedDownload.mockResolvedValue({
      blob: new Blob(["x"]),
      filename: "demo_results.csv",
      empty: false,
    } as Awaited<ReturnType<typeof api.downloadReportCsv>>);
    renderCard();
    await user.click(screen.getByRole("button", { name: /download diverse csv/i }));
    await waitFor(() => expect(mockedDownload).toHaveBeenCalledTimes(1));
    expect(mockedDownload).toHaveBeenCalledWith("demo", "comparable", null, {
      mode: "per_cluster",
      perGroup: 1,
      topN: 50,
    });
  });

  it("shows the Academic tier message instead of the export, keeping the figures", () => {
    renderCard({ diverseExportEnabled: false });
    expect(screen.queryByRole("button", { name: /download diverse csv/i })).toBeNull();
    expect(screen.getByText(/Pro: cluster-aware export/)).toBeInTheDocument();
    // The summary itself is not gated.
    expect(screen.getByTestId("diversity-note")).toBeInTheDocument();
  });

  it("says so when the rows carry no scaffold columns at all", () => {
    renderCard({ rows: [{ Ligand_ID: "a" }] });
    expect(screen.getByText(/No scaffold or cluster columns on these rows yet/)).toBeInTheDocument();
  });
});
