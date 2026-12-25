import { useEffect, useRef, useState } from "react";
import { api, type SeenBeforeEntry, type SeenBeforeResult } from "../api";

/**
 * "Have we docked this before?" — the check that happens *before* an hour of
 * compute, not after. Every tier: it only prevents wasted work.
 *
 * Deliberately quiet about failure. The registry is an index, so a lookup that
 * errors (no registry yet, an older server, a SMILES RDKit cannot key) must
 * never look like a reason not to submit the run; it just says nothing.
 */
export function useSeenBefore(
  stationId: string | null,
  ligands: Record<string, string>,
  { debounceMs = 450 }: { debounceMs?: number } = {},
): { result: SeenBeforeResult | null; checking: boolean } {
  const [result, setResult] = useState<SeenBeforeResult | null>(null);
  const [checking, setChecking] = useState(false);
  const generation = useRef(0);
  const signature = JSON.stringify(ligands);

  useEffect(() => {
    const names = Object.keys(ligands);
    if (!stationId || names.length === 0) {
      setResult(null);
      setChecking(false);
      return;
    }
    const mine = ++generation.current;
    setChecking(true);
    const timer = window.setTimeout(() => {
      void api
        .compoundsSeenBefore(stationId, ligands)
        .then((res) => {
          if (generation.current === mine) setResult(res);
        })
        .catch(() => {
          if (generation.current === mine) setResult(null);
        })
        .finally(() => {
          if (generation.current === mine) setChecking(false);
        });
    }, debounceMs);
    return () => {
      window.clearTimeout(timer);
    };
    // signature covers the ligand map by value; stationId scopes the registry.
  }, [stationId, signature, debounceMs]);

  return { result, checking };
}

function scoreText(value: number | null | undefined): string {
  return typeof value === "number" ? `${value.toFixed(2)} kcal/mol` : "no score recorded";
}

function decisionText(entry: SeenBeforeEntry): string {
  const state = entry.previous_decision?.state || "untriaged";
  const reason = entry.previous_decision?.reason;
  if (state === "untriaged") return "not triaged yet";
  return reason ? `${state} — "${reason}"` : state;
}

/** The inline signal itself. Renders nothing when nothing was recognised. */
export function SeenBeforeNotice({
  result,
  checking,
}: {
  result: SeenBeforeResult | null;
  checking?: boolean;
}) {
  if (checking && !result) {
    return (
      <p className="muted" style={{ marginBottom: 0 }} role="status">
        Checking whether these have been docked here before…
      </p>
    );
  }
  if (!result) return null;
  const known = result.checked.filter((entry) => entry.known);
  const related = result.checked.filter(
    (entry) => !entry.known && (entry.related_by_skeleton?.length || 0) > 0,
  );
  if (!known.length && !related.length) return null;

  return (
    <div className="warn-banner" role="status" data-testid="seen-before-notice">
      {known.length > 0 && (
        <>
          <strong>
            Already docked in this project: {known.length} of {result.checked.length}
          </strong>
          <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
            {known.map((entry) => (
              <li key={entry.inchikey || entry.input_smiles}>
                <code>{entry.ligand_name || entry.input_smiles}</code> — best{" "}
                {scoreText(entry.previous_best_score)} over {entry.run_count ?? 0} run
                {entry.run_count === 1 ? "" : "s"}
                {entry.best_per_target && entry.best_per_target.length > 0 && (
                  <>
                    {" "}
                    (
                    {entry.best_per_target
                      .map((best) => `${best.target || "unnamed target"} ${best.best_score.toFixed(2)}`)
                      .join(", ")}
                    )
                  </>
                )}
                ; decision: {decisionText(entry)}
              </li>
            ))}
          </ul>
          <p className="muted" style={{ marginBottom: 0, marginTop: "0.4rem" }}>
            You can still dock them — this is a heads-up, not a block. Open Compounds for the full
            cross-run history.
          </p>
        </>
      )}
      {related.length > 0 && (
        <p className="muted" style={{ marginBottom: 0, marginTop: known.length ? "0.5rem" : 0 }}>
          {related.length} other ligand{related.length === 1 ? " shares" : "s share"} a skeleton with
          something already docked here (a different stereoisomer, protomer or salt form), so the
          earlier result is related but not the same structure.
        </p>
      )}
    </div>
  );
}
