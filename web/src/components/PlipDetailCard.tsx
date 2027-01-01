/** Rich PLIP interaction card + shared pocket residues. */

import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { Tip } from "../Tip";

// "H-bond candidate (donor–acceptor ≤ 4.1 Å)", not "H-bond": PLIP detects these by
// distance and geometry, so they are candidates, not confirmed bonds, and 4.1 Å is the
// donor–acceptor cutoff it applies (owner decision, KNOWN-PROBLEMS #3).
export const CONTACT_FIELDS: Array<[string, string, string]> = [
  ["H-bond candidate (donor–acceptor ≤ 4.1 Å)", "Num_H_Bonds", "H_Bond_Residues"],
  ["Hydrophobic", "Num_Hydrophobic", "Hydrophobic_Residues"],
  ["Pi-stack", "Num_Pi_Stacking", "Pi_Stacking_Residues"],
  ["Salt", "Num_Salt_Bridges", "Salt_Bridge_Residues"],
  ["Halogen", "Num_Halogen", "Halogen_Residues"],
  ["Water", "Num_Water_Bridges", "Water_Bridge_Residues"],
  ["Metal", "Num_Metal", "Metal_Residues"],
];

export function PlipDetailCard({
  stationId,
  plipRows,
  viewScope,
  selectedRunId,
}: {
  stationId: string;
  plipRows: Record<string, string>[];
  viewScope: string;
  selectedRunId: string | null;
}) {
  const options = useMemo(() => {
    return plipRows.map((r, i) => {
      const lig = String(r.Ligand || r.ligand || `lig-${i}`);
      const target = String(r.Receptor || r.Target || "");
      return { key: `${lig}@@${target}`, lig, target, row: r };
    });
  }, [plipRows]);

  const [selectedKey, setSelectedKey] = useState("");
  const [shared, setShared] = useState<string[]>([]);

  useEffect(() => {
    if (!options.length) {
      setSelectedKey("");
      return;
    }
    setSelectedKey((prev) => (prev && options.some((o) => o.key === prev) ? prev : options[0].key));
  }, [options]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await api.plipSharedPocket(stationId, {
          view_scope: viewScope,
          selected_run_id: viewScope === "selected" ? selectedRunId : null,
          top_n: 5,
        });
        if (!cancelled) setShared(res.residues || []);
      } catch {
        if (!cancelled) setShared([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [stationId, viewScope, selectedRunId, plipRows.length]);

  if (!options.length) return null;

  const selected = options.find((o) => o.key === selectedKey) || options[0];
  const row = selected.row;
  const status = String(row.PLIP_Status || "ok").toLowerCase();

  return (
    <div className="card">
      <h3>
        Ligand interaction card{" "}
        <Tip text="Per-ligand PLIP contact badges and shared pocket residues across top binders." />
      </h3>
      <label>
        Select ligand
        <select
          value={selected.key}
          onChange={(e) => setSelectedKey(e.target.value)}
          style={{ display: "block", marginTop: "0.35rem", minWidth: "16rem" }}
        >
          {options.slice(0, 500).map((o) => (
            <option key={o.key} value={o.key}>
              {o.target ? `${o.lig} @ ${o.target}` : o.lig}
            </option>
          ))}
        </select>
      </label>

      {status === "failed" ? (
        <div className="error" style={{ marginTop: "0.75rem" }}>
          PLIP failed: {row.PLIP_Error || "unknown error"}. Use Analyze missing PLIP above.
        </div>
      ) : (
        <>
          <div className="metric-row" style={{ marginTop: "0.85rem" }}>
            <div>
              <div className="metric-val">{row.Num_Total_Contacts || "0"}</div>
              <div className="muted">Total contacts</div>
            </div>
            <div>
              <div className="metric-val">{row.Interaction_Score || "—"}</div>
              <div className="muted">Interaction score</div>
            </div>
            <div>
              <div className="metric-val">{row.Poses_Analyzed || "1"}</div>
              <div className="muted">Poses analyzed</div>
            </div>
          </div>
          <ul className="prep-list" style={{ marginTop: "0.75rem" }}>
            {CONTACT_FIELDS.map(([label, countCol, resCol]) => {
              const count = Number(row[countCol] || 0);
              if (!count) return null;
              return (
                <li key={label}>
                  <strong>{label}</strong> ({count}): {row[resCol] || "None"}
                </li>
              );
            })}
          </ul>
          {row.Consensus_Contacts &&
            !["none", "nan", ""].includes(String(row.Consensus_Contacts).toLowerCase()) && (
              <p className="muted">Consensus contacts (Pro multi-pose): {row.Consensus_Contacts}</p>
            )}
        </>
      )}

      {shared.length > 0 && (
        <p style={{ marginTop: "0.85rem" }}>
          <strong>Shared pocket residues (top binders):</strong> {shared.join(", ")}
        </p>
      )}
    </div>
  );
}
