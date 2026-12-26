/** Hits-tab ligand detail drawer. */

import { useEffect, useMemo, useState } from "react";
import { api, type StructurePreview } from "../api";
import { StructurePreviewCard } from "./StructurePreviewCard";
import { triggerDownload } from "../download";
import { Tip } from "../Tip";
import { PoseValidityPanel } from "./PoseValidityBadge";

function cell(v: unknown): string {
  if (v == null || v === "") return "—";
  return String(v);
}

function bandOf(row: Record<string, unknown>): string {
  for (const c of ["Heuristic_Binder_Band", "Binder_Band", "binder_band"]) {
    if (row[c] != null && String(row[c])) return String(row[c]);
  }
  return "—";
}

export function LigandDetailDrawer({
  stationId,
  rows,
  selectedKey,
  onSelect,
}: {
  stationId: string;
  rows: Record<string, unknown>[];
  selectedKey: string | null;
  onSelect: (key: string | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<StructurePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const options = useMemo(() => {
    return rows.map((r, i) => {
      const lig = String(r.Ligand_ID || r.ligand_id || r.Ligand || r.ligand_name || `row-${i}`);
      const target = String(r.Target || r.target || "");
      const key = `${lig}@@${target}`;
      return { key, lig, target, row: r };
    });
  }, [rows]);

  const selected = options.find((o) => o.key === selectedKey) || options[0] || null;
  const smiles = String(selected?.row?.SMILES || selected?.row?.smiles || "").trim();
  const ligName = selected?.lig || "";

  useEffect(() => {
    if (!stationId || !smiles) {
      setPreview(null);
      setPreviewError(null);
      setPreviewLoading(false);
      return;
    }
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError(null);
    setPreview(null);
    void api
      .structurePreview(stationId, { smiles, name: ligName })
      .then((drawn) => {
        if (!cancelled) setPreview(drawn);
      })
      .catch((e: unknown) => {
        if (!cancelled) setPreviewError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, smiles, ligName]);

  async function downloadPose() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const stem = selected.lig;
      const target = selected.target || "unknown";
      // The row's own run: without it the server reads only the latest run's poses.
      const runId = String(selected.row.run_id || selected.row.Run_ID || "").trim() || null;
      const { blob, filename } = await api.downloadPosePdbqt(stationId, target, stem, runId);
      setMsg(triggerDownload(blob, filename || `${stem}_docked.pdbqt`));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!options.length) return null;

  const row = selected?.row || {};

  return (
    <div className="card">
      <h3>
        Ligand detail{" "}
        <Tip text="Inspect a hit row and download the best docked pose PDBQT." />
      </h3>
      <label>
        Select ligand
        <select
          value={selected?.key || ""}
          onChange={(e) => onSelect(e.target.value || null)}
          style={{ display: "block", marginTop: "0.35rem", minWidth: "16rem" }}
        >
          {options.slice(0, 500).map((o) => (
            <option key={o.key} value={o.key}>
              {o.target ? `${o.lig} @ ${o.target}` : o.lig}
            </option>
          ))}
        </select>
      </label>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}
      {selected && (
        <div className="metric-row" style={{ marginTop: "0.85rem" }}>
          <div>
            <div className="metric-val">{cell(row.Docking_Score_kcal_mol || row.best_affinity)}</div>
            <div className="muted">Docking score</div>
          </div>
          <div>
            <div className="metric-val">{bandOf(row)}</div>
            <div className="muted">Binder strength</div>
          </div>
          <div>
            <div className="metric-val">{cell(row.Interaction_Score)}</div>
            <div className="muted">Interaction score</div>
          </div>
        </div>
      )}
      {/* Pose validity above the score and the structure: if this pose is not
          physically possible, that is the first thing a chemist needs to know
          about it, not a footnote under the ADMET line. */}
      {selected && <PoseValidityPanel row={row} />}
      {selected && (
        <div style={{ marginTop: "0.75rem" }}>
          <p>
            <strong>Target:</strong> {selected.target || "—"}
          </p>
          <p>
            <strong>SMILES:</strong> <code>{cell(row.SMILES || row.smiles)}</code>
          </p>
          <StructurePreviewCard
            compact
            previews={preview ? [preview] : []}
            loading={previewLoading}
            error={previewError}
            empty={smiles ? "Drawing this hit…" : "No SMILES on this row."}
          />
          <p>
            <strong>PLIP:</strong> {cell(row.Key_Interactions_PLIP || row.Key_Interactions)}
          </p>
          <p className="muted">
            ADMET: MW={cell(row.MW)} LogP={cell(row.LogP)} QED={cell(row.QED)} Lipinski=
            {cell(row.Lipinski_Pass || row.Lipinski)}
          </p>
          <button type="button" className="secondary" disabled={busy} onClick={() => void downloadPose()}>
            Download best pose (PDBQT)
          </button>
        </div>
      )}
    </div>
  );
}
