import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type CompoundDetail,
  type CompoundRegistryMeta,
  type CompoundRow,
  type CompoundSearch,
} from "../api";
import { NoStationCard } from "../components/NoStationNotice";
import { finishDownload } from "../download";
import { useAppState } from "../state";

const DECISION_LABELS: Record<string, string> = {
  untriaged: "Untriaged",
  shortlisted: "Shortlisted",
  ordered: "Ordered",
  rejected: "Rejected",
};

function score(value: number | null | undefined): string {
  return typeof value === "number" ? value.toFixed(2) : "—";
}

function when(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function DecisionPill({ state }: { state: string }) {
  return <span className="pill">{DECISION_LABELS[state] || state}</span>;
}

/**
 * The compound-shaped view of a run-shaped app: one row per compound, every
 * run it appeared in, the best score per target, and the triage decision with
 * its full history. Pro+; the "already docked here?" check on the Ligands page
 * works on every tier.
 */
export function CompoundsPage() {
  const { stationId } = useAppState();
  const [meta, setMeta] = useState<CompoundRegistryMeta | null>(null);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState<CompoundSearch | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [detail, setDetail] = useState<CompoundDetail | null>(null);
  const [decisionState, setDecisionState] = useState("shortlisted");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (q: string) => {
      if (!stationId) return;
      setBusy(true);
      setError(null);
      try {
        setSearch(await api.compounds(stationId, q));
      } catch (e) {
        setSearch(null);
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
    },
    [stationId],
  );

  useEffect(() => {
    if (!stationId) return;
    void api
      .compoundRegistryMeta()
      .then(setMeta)
      .catch(() => setMeta(null));
    void load("");
    setSelected([]);
    setDetail(null);
  }, [stationId, load]);

  const rows: CompoundRow[] = useMemo(() => search?.compounds ?? [], [search]);
  const allSelected = rows.length > 0 && selected.length === rows.length;

  if (!stationId) return <NoStationCard />;

  function toggle(inchikey: string) {
    setSelected((current) =>
      current.includes(inchikey)
        ? current.filter((key) => key !== inchikey)
        : [...current, inchikey],
    );
  }

  async function openDetail(inchikey: string) {
    if (!stationId) return;
    setError(null);
    try {
      setDetail(await api.compound(stationId, inchikey));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function applyDecision() {
    if (!stationId || selected.length === 0) return;
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      const res = await api.recordCompoundDecisions(stationId, {
        inchikeys: selected,
        state: decisionState,
        reason: reason.trim() || undefined,
      });
      setMsg(
        `Recorded "${decisionState}" for ${res.recorded} compound(s). Earlier decisions are kept.`,
      );
      setReason("");
      await load(query);
      if (detail) await openDetail(detail.inchikey);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runBackfill() {
    if (!stationId) return;
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      const report = await api.backfillCompounds(stationId);
      setMsg(
        `Indexed ${report.runs_indexed} run(s) (${report.runs_skipped} already up to date), ` +
          `${report.observations} compound/run record(s).` +
          (report.unparseable ? ` ${report.unparseable} ligand(s) had no usable structure.` : ""),
      );
      await load(query);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function download(fmt: "csv" | "xlsx") {
    if (!stationId) return;
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      const res = await api.downloadCompoundRegistry(stationId, fmt);
      const outcome = finishDownload(res, "the registry holds no compounds yet.");
      setMsg(outcome.text);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (meta && !meta.cross_run_view_enabled) {
    return (
      <div className="card">
        <h2>Compounds</h2>
        <p>
          The cross-run compound registry — one row per compound, every run it appeared in, and the
          triage decisions behind it — is part of Arene Docking Pro.
        </p>
        <p className="muted">
          The "already docked in this project" check on the Ligands page stays available on every
          tier, so you are never charged to avoid re-docking your own work.
        </p>
      </div>
    );
  }

  return (
    <>
      <div className="card">
        <h2>Compounds</h2>
        <p className="muted" style={{ marginTop: 0 }}>
          Every compound this project has docked, across runs. Search by SMILES, InChIKey or ligand
          id.
        </p>
        <div className="row">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") void load(query);
            }}
            placeholder="CCO, BSYNRYMUTXBXSQ-UHFFFAOYSA-N, or a ligand id"
            style={{ minWidth: "22rem", fontFamily: "ui-monospace, monospace" }}
            aria-label="Search compounds"
          />
          <button type="button" disabled={busy} onClick={() => void load(query)}>
            Search
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setQuery("");
              void load("");
            }}
          >
            Clear
          </button>
          <button type="button" disabled={busy} onClick={() => void runBackfill()}>
            Index existing runs
          </button>
          <button type="button" disabled={busy} onClick={() => void download("csv")}>
            Export CSV
          </button>
          <button type="button" disabled={busy} onClick={() => void download("xlsx")}>
            Export Excel
          </button>
        </div>
        {msg && <p className="success-text">{msg}</p>}
        {error && <p className="error-text">{error}</p>}
        {meta && (
          <p className="muted" style={{ marginBottom: 0, marginTop: "0.6rem" }}>
            {meta.identity_caveat}
          </p>
        )}
      </div>

      <div className="card">
        <h3>
          {search ? `${search.total} compound(s)` : "Compounds"}
          {search && search.matched_as !== "all" ? ` · matched by ${search.matched_as}` : ""}
        </h3>
        {rows.length === 0 ? (
          <p className="muted">
            {search?.registry_present === false || search?.total === 0
              ? 'Nothing indexed yet. Use "Index existing runs" to read the runs this project already has.'
              : "No compound matched that search."}
          </p>
        ) : (
          <>
            <div className="row" style={{ alignItems: "flex-end" }}>
              <label>
                Decision
                <select
                  value={decisionState}
                  onChange={(event) => setDecisionState(event.target.value)}
                >
                  {(meta?.decision_states || ["untriaged", "shortlisted", "ordered", "rejected"]).map(
                    (state) => (
                      <option key={state} value={state}>
                        {DECISION_LABELS[state] || state}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <label style={{ flex: 1 }}>
                Reason (kept forever, alongside every earlier decision)
                <input
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  placeholder="e.g. good pose, clean ADMET — order for assay"
                />
              </label>
              <button
                type="button"
                disabled={busy || selected.length === 0}
                onClick={() => void applyDecision()}
              >
                Apply to {selected.length} selected
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>
                    <input
                      type="checkbox"
                      checked={allSelected}
                      aria-label="Select all compounds"
                      onChange={() =>
                        setSelected(allSelected ? [] : rows.map((row) => row.inchikey))
                      }
                    />
                  </th>
                  <th>Ligand id(s)</th>
                  <th>InChIKey</th>
                  <th>Runs</th>
                  <th>Best score</th>
                  <th>Best per target</th>
                  <th>Decision</th>
                  <th>First seen</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.inchikey}>
                    <td>
                      <input
                        type="checkbox"
                        checked={selected.includes(row.inchikey)}
                        aria-label={`Select ${row.inchikey}`}
                        onChange={() => toggle(row.inchikey)}
                      />
                    </td>
                    <td>{row.ligand_names.join(", ") || "—"}</td>
                    <td>
                      <button
                        type="button"
                        className="linkish"
                        onClick={() => void openDetail(row.inchikey)}
                      >
                        <code>{row.inchikey}</code>
                      </button>
                    </td>
                    <td>{row.run_count}</td>
                    <td>{score(row.best_score)}</td>
                    <td>
                      {row.best_per_target
                        .map((best) => `${best.target || "unnamed"}: ${score(best.best_score)}`)
                        .join("; ") || "—"}
                    </td>
                    <td>
                      <DecisionPill state={row.current_decision?.state || "untriaged"} />
                    </td>
                    <td>{when(row.first_seen_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>

      {detail && (
        <div className="card" data-testid="compound-detail">
          <h3>
            {detail.ligand_names.join(", ") || detail.inchikey}{" "}
            <DecisionPill state={detail.current_decision?.state || "untriaged"} />
          </h3>
          <p className="muted" style={{ marginTop: 0 }}>
            <code>{detail.inchikey}</code> · skeleton <code>{detail.skeleton}</code> ·{" "}
            <code>{detail.canonical_smiles}</code>
          </p>
          <p className="muted">Normalisation applied: {detail.normalisation}</p>

          <h4>Runs</h4>
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Target</th>
                <th>Ligand id</th>
                <th>Score</th>
                <th>CNN affinity</th>
              </tr>
            </thead>
            <tbody>
              {detail.runs.map((run) => (
                <tr key={`${run.run_id}-${run.target}-${run.ligand_name}`}>
                  <td>{run.run_id}</td>
                  <td>{run.target || "—"}</td>
                  <td>{run.ligand_name || "—"}</td>
                  <td>{score(run.score)}</td>
                  <td>{score(run.cnn_affinity)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h4>Decision history</h4>
          {detail.decision_history.length === 0 ? (
            <p className="muted">No decision recorded yet.</p>
          ) : (
            <ol>
              {detail.decision_history.map((entry) => (
                <li key={entry.id}>
                  <strong>{DECISION_LABELS[entry.state] || entry.state}</strong> ·{" "}
                  {entry.decided_by} · {when(entry.decided_at)}
                  {entry.reason ? ` — ${entry.reason}` : ""}
                </li>
              ))}
            </ol>
          )}
          <p className="muted">
            Decisions are append-only: a new decision is added, never written over the last one.
          </p>

          {detail.related_by_skeleton.length > 0 && (
            <>
              <h4>Related structures in this project</h4>
              <p className="muted" style={{ marginTop: 0 }}>
                Same skeleton, different full InChIKey — a stereoisomer, protomer or tautomer, kept
                as its own compound.
              </p>
              <ul>
                {detail.related_by_skeleton.map((related) => (
                  <li key={related.inchikey}>
                    <button
                      type="button"
                      className="linkish"
                      onClick={() => void openDetail(related.inchikey)}
                    >
                      <code>{related.inchikey}</code>
                    </button>{" "}
                    <code>{related.canonical_smiles}</code>
                  </li>
                ))}
              </ul>
            </>
          )}

          {detail.other_projects && detail.other_projects.length > 0 && (
            <>
              <h4>Also registered in</h4>
              <ul>
                {detail.other_projects.map((entry) => (
                  <li key={entry.station_id}>{entry.station_id}</li>
                ))}
              </ul>
            </>
          )}

          <button type="button" onClick={() => setDetail(null)}>
            Close
          </button>
        </div>
      )}
    </>
  );
}
