/**
 * The highest-value moment in the compound registry: being told a ligand has
 * already been docked in this project *before* an hour of compute goes into
 * docking it again.
 *
 * Three things are load-bearing and each is tested here: it fires on a repeat,
 * it stays silent on a novel ligand (a false "already done" would be worse
 * than no signal), and a lookup that fails says nothing at all rather than
 * looking like a reason not to submit the run.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SeenBeforeNotice, useSeenBefore } from "./SeenBeforeNotice";
import { api, type SeenBeforeResult } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: { ...real.api, compoundsSeenBefore: vi.fn() },
  };
});

const mockedSeenBefore = vi.mocked(api.compoundsSeenBefore);

function Probe({ ligands }: { ligands: Record<string, string> }) {
  const { result, checking } = useSeenBefore("demo", ligands, { debounceMs: 0 });
  return <SeenBeforeNotice result={result} checking={checking} />;
}

const KNOWN: SeenBeforeResult = {
  station_id: "demo",
  known_count: 1,
  checked: [
    {
      ligand_name: "ASP-001",
      input_smiles: "CC(=O)Oc1ccccc1C(=O)O",
      known: true,
      inchikey: "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
      skeleton: "BSYNRYMUTXBXSQ",
      run_count: 3,
      previous_best_score: -8.42,
      best_per_target: [
        { target: "COX1", best_score: -8.42, run_id: "run-2" },
        { target: "COX2", best_score: -6.8, run_id: "run-3" },
      ],
      previous_decision: {
        state: "rejected",
        reason: "hydrolyses in buffer",
        decided_by: "march@lab.test",
      },
    },
  ],
};

const NOVEL: SeenBeforeResult = {
  station_id: "demo",
  known_count: 0,
  checked: [
    {
      ligand_name: "NEW-001",
      input_smiles: "CCO",
      known: false,
      inchikey: "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
      skeleton: "LFQSCWFLJHTTHZ",
      related_by_skeleton: [],
    },
  ],
};

describe("seen-before signal", () => {
  beforeEach(() => {
    mockedSeenBefore.mockReset();
  });

  it("names the previous best score and the previous decision on a repeat", async () => {
    mockedSeenBefore.mockResolvedValue(KNOWN);
    render(<Probe ligands={{ "ASP-001": "CC(=O)Oc1ccccc1C(=O)O" }} />);

    const notice = await screen.findByTestId("seen-before-notice");
    expect(notice).toHaveTextContent("Already docked in this project: 1 of 1");
    expect(notice).toHaveTextContent("-8.42 kcal/mol");
    expect(notice).toHaveTextContent("over 3 runs");
    expect(notice).toHaveTextContent("COX1 -8.42");
    expect(notice).toHaveTextContent("COX2 -6.80");
    expect(notice).toHaveTextContent('rejected — "hydrolyses in buffer"');
  });

  it("says nothing at all for a ligand this project has not docked", async () => {
    mockedSeenBefore.mockResolvedValue(NOVEL);
    render(<Probe ligands={{ "NEW-001": "CCO" }} />);

    await waitFor(() => expect(mockedSeenBefore).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.queryByText(/Checking whether/)).not.toBeInTheDocument(),
    );
    expect(screen.queryByTestId("seen-before-notice")).not.toBeInTheDocument();
  });

  it("flags a shared skeleton as related, not as the same compound", async () => {
    mockedSeenBefore.mockResolvedValue({
      station_id: "demo",
      known_count: 0,
      checked: [
        {
          ligand_name: "D-Ala",
          input_smiles: "C[C@H](N)C(=O)O",
          known: false,
          inchikey: "QNAYBMKLOCPYGJ-UWTATZPHSA-N",
          skeleton: "QNAYBMKLOCPYGJ",
          related_by_skeleton: [
            { inchikey: "QNAYBMKLOCPYGJ-REOHCLBHSA-N", canonical_smiles: "C[C@@H](N)C(=O)O" },
          ],
        },
      ],
    });
    render(<Probe ligands={{ "D-Ala": "C[C@H](N)C(=O)O" }} />);

    const notice = await screen.findByTestId("seen-before-notice");
    expect(notice).toHaveTextContent(/shares a skeleton with something already docked here/);
    expect(notice).not.toHaveTextContent("Already docked in this project");
  });

  it("stays silent when the lookup fails, so it never blocks a run", async () => {
    mockedSeenBefore.mockRejectedValue(new Error("no registry on this server"));
    render(<Probe ligands={{ "ASP-001": "CC(=O)Oc1ccccc1C(=O)O" }} />);

    await waitFor(() => expect(mockedSeenBefore).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.queryByText(/Checking whether/)).not.toBeInTheDocument(),
    );
    expect(screen.queryByTestId("seen-before-notice")).not.toBeInTheDocument();
  });

  it("checks nothing while the paste box is empty", async () => {
    mockedSeenBefore.mockResolvedValue(NOVEL);
    render(<Probe ligands={{}} />);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(mockedSeenBefore).not.toHaveBeenCalled();
  });
});
