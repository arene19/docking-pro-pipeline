import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  api,
  sanitizeStationId,
  type FirstRunStatus,
  type Station,
  type StationList,
  type StationTransferInventory,
} from "../api";
import { stationListReason } from "../components/stationListStatus";
import { useAppState } from "../state";

function firstRunPromptSessionKey(stationId: string) {
  return `arene_first_run_prompt_dismissed_${stationId}`;
}

export function StationsPage() {
  const navigate = useNavigate();
  const { stationId, setStationId, bootstrapped, tierHint, switchApiKey } = useAppState();
  const isProPlus = tierHint === "pro" || tierHint === "enterprise";
  const [listing, setListing] = useState<StationList | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const stations: Station[] = useMemo(() => listing?.stations || [], [listing]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [wizardPending, setWizardPending] = useState(false);
  const [canDelete, setCanDelete] = useState(true);
  const [deleteBlockers, setDeleteBlockers] = useState<string[]>([]);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [activeMeta, setActiveMeta] = useState<Record<string, unknown> | null>(null);
  const [firstRun, setFirstRun] = useState<FirstRunStatus | null>(null);
  const [showFirstRunPrompt, setShowFirstRunPrompt] = useState(false);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );

  const [transferSource, setTransferSource] = useState("");
  const [inventory, setInventory] = useState<StationTransferInventory | null>(null);
  const [selectedProteins, setSelectedProteins] = useState<string[]>([]);
  const [selectedLigands, setSelectedLigands] = useState<string[]>([]);
  const [overwrite, setOverwrite] = useState(false);
  const [transferBusy, setTransferBusy] = useState(false);

  const otherStations = useMemo(
    () => stations.filter((s) => s.id !== stationId),
    [stations, stationId],
  );

  async function refresh() {
    setLoading(true);
    setError(null);
    setListError(null);
    try {
      const data = await api.listStations();
      setListing({ ...data, stations: data.stations || [] });
      try {
        const caps = await api.adminCapabilities();
        setCanDelete(caps.permissions?.delete_stations !== false);
      } catch {
        setCanDelete(true);
      }
    } catch (e) {
      setListing(null);
      setListError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  const listReason = stationListReason(listing, listError);
  const canCreate = listing?.can_create !== false;
  const newStationId = name.trim() ? sanitizeStationId(name) : "";
  const nameTaken = Boolean(newStationId && listing?.taken_ids?.includes(newStationId));
  const unopenableRows = [
    ...(listing?.unreadable || []).map((u) => ({
      id: u.id,
      reason: `station.yaml could not be read (${u.error || "unknown error"})`,
    })),
    ...(listing?.incomplete || []).map((u) => ({
      id: u.id,
      reason: "folder has no station.yaml (incomplete station)",
    })),
  ];

  // 13#4: each load gets a number; only the latest may write state, so a slow
  // answer for the previously selected station can't show (or act) under this one.
  const metaSeq = useRef(0);
  const metaLoadedFor = useRef<string | null>(null);

  async function loadActiveMeta(id: string | null) {
    const seq = ++metaSeq.current;
    const latest = () => metaSeq.current === seq;
    if (id !== metaLoadedFor.current) {
      // Switching stations: never show the previous station's card meanwhile.
      metaLoadedFor.current = id;
      setActiveMeta(null);
      setWizardPending(false);
      setDeleteBlockers([]);
      setFirstRun(null);
      setShowFirstRunPrompt(false);
    }
    if (!id) {
      setActiveMeta(null);
      setWizardPending(false);
      setDeleteBlockers([]);
      setFirstRun(null);
      setShowFirstRunPrompt(false);
      return;
    }
    try {
      const detail = await api.getStation(id);
      if (!latest()) return;
      setActiveMeta(detail.meta || {});
      setDeleteBlockers(detail.delete_blockers || []);
      const pending = Boolean(detail.meta?.onboarding_wizard_pending);
      setWizardPending(pending);
      if (isProPlus) {
        try {
          const fr = await api.firstRunStatus(id);
          if (!latest()) return;
          setFirstRun(fr);
          const dismissed = sessionStorage.getItem(firstRunPromptSessionKey(id)) === "1";
          setShowFirstRunPrompt(Boolean(fr.prompt_eligible && !pending && !dismissed));
        } catch {
          if (!latest()) return;
          setFirstRun(null);
          setShowFirstRunPrompt(false);
        }
      } else {
        setFirstRun(null);
        setShowFirstRunPrompt(false);
      }
    } catch {
      if (!latest()) return;
      setActiveMeta(null);
      setWizardPending(false);
      setFirstRun(null);
      setShowFirstRunPrompt(false);
    }
  }

  useEffect(() => {
    if (!bootstrapped) return;
    void refresh();
  }, [bootstrapped]);

  useEffect(() => {
    void loadActiveMeta(stationId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stationId, isProPlus]);

  useEffect(() => {
    if (tierHint !== "academic") return;
    void api
      .tierComparison()
      .then((res) => {
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, [tierHint]);

  useEffect(() => {
    setTransferSource("");
    setInventory(null);
    setSelectedProteins([]);
    setSelectedLigands([]);
    setOverwrite(false);
  }, [stationId]);

  useEffect(() => {
    if (!transferSource) {
      setInventory(null);
      setSelectedProteins([]);
      setSelectedLigands([]);
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const inv = await api.transferInventory(transferSource);
        if (cancelled) return;
        setInventory(inv);
        setSelectedProteins([]);
        setSelectedLigands([]);
      } catch (e) {
        if (cancelled) return;
        setInventory(null);
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [transferSource]);

  async function onCreate() {
    if (!name.trim() || nameTaken) return;
    setError(null);
    try {
      const created = await api.createStation(name.trim(), description.trim());
      setName("");
      setDescription("");
      setStationId(created.id);
      setWizardPending(true);
      setMsg(`Created station ${created.id}`);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function onDelete(id: string) {
    setError(null);
    try {
      await api.deleteStation(id);
      if (stationId === id) setStationId(null);
      setConfirmDelete(null);
      setMsg(`Deleted station ${id}`);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function resolveWizard(mode: "demo" | "empty") {
    if (!stationId) return;
    setError(null);
    try {
      await api.resolveOnboarding(stationId, mode);
      setWizardPending(false);
      setMsg(
        mode === "demo"
          ? "Demo project loaded — run it on the Run tab, then try your own target."
          : "Starting empty project.",
      );
      await loadActiveMeta(stationId);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function dismissFirstRunPrompt() {
    if (stationId) sessionStorage.setItem(firstRunPromptSessionKey(stationId), "1");
    setShowFirstRunPrompt(false);
  }

  async function skipFirstRun() {
    if (!stationId) return;
    setError(null);
    try {
      await api.firstRunAction(stationId, "skip");
      dismissFirstRunPrompt();
      setMsg("Guided setup skipped — use Setup / Run / Results as usual.");
      await loadActiveMeta(stationId);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function replayFirstRun() {
    if (!stationId) return;
    setError(null);
    try {
      await api.firstRunAction(stationId, "reset");
      sessionStorage.removeItem(firstRunPromptSessionKey(stationId));
      navigate("/first-run");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function toggleName(list: string[], itemName: string, setList: (next: string[]) => void) {
    setList(list.includes(itemName) ? list.filter((n) => n !== itemName) : [...list, itemName]);
  }

  async function onTransfer() {
    if (!stationId || !transferSource) return;
    if (!selectedProteins.length && !selectedLigands.length) {
      setError("Select at least one protein or ligand to copy.");
      return;
    }
    setTransferBusy(true);
    setError(null);
    try {
      const result = await api.transferAssets(stationId, {
        source_station_id: transferSource,
        proteins: selectedProteins,
        ligands: selectedLigands,
        overwrite,
      });
      const parts: string[] = [];
      if (result.copied_proteins.length) parts.push(`proteins +${result.copied_proteins.join(", ")}`);
      if (result.overwritten_proteins.length) {
        parts.push(`proteins overwritten ${result.overwritten_proteins.join(", ")}`);
      }
      if (result.skipped_proteins.length) parts.push(`proteins skipped ${result.skipped_proteins.join(", ")}`);
      if (result.omitted_proteins?.length) {
        parts.push(`proteins not copied (PDB missing) ${result.omitted_proteins.join(", ")}`);
      }
      if (result.binding_sites_not_copied?.length) {
        parts.push(`binding site not copied for ${result.binding_sites_not_copied.join(", ")}`);
      }
      if (result.copied_ligands.length) parts.push(`ligands +${result.copied_ligands.join(", ")}`);
      if (result.overwritten_ligands.length) {
        parts.push(`ligands overwritten ${result.overwritten_ligands.join(", ")}`);
      }
      if (result.skipped_ligands.length) parts.push(`ligands skipped ${result.skipped_ligands.join(", ")}`);
      if (result.errors.length) parts.push(`notes: ${result.errors.join("; ")}`);
      setMsg(
        parts.length
          ? `Copied from ${result.source_station_id} → ${result.dest_station_id}: ${parts.join(" · ")}`
          : "Nothing transferred.",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setTransferBusy(false);
    }
  }

  return (
    <>
      <div className="hero">
        <h2>Docking Stations</h2>
        <p>Select or create a workspace for your docking project.</p>
      </div>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}

      {wizardPending && stationId && (
        <div className="card">
          <h3>Welcome — choose how to start this Docking Station</h3>
          <div className="form-grid">
            <div>
              <strong>Load demo project</strong>
              <p className="muted">VKORC1 with warfarin and aspirin, set up and ready to dock. Run it to see results.</p>
              <button type="button" onClick={() => void resolveWizard("demo")}>
                Load demo project
              </button>
            </div>
            <div>
              <strong>Empty project</strong>
              <p className="muted">Start from scratch with your own targets and compounds.</p>
              <button type="button" className="secondary" onClick={() => void resolveWizard("empty")}>
                Start empty
              </button>
            </div>
          </div>
        </div>
      )}

      {isProPlus && stationId && !wizardPending && showFirstRunPrompt && (
        <div className="card">
          <h3>Try the guided first docking?</h3>
          <p className="muted">
            In about an hour: load a structure, find where the drug binds, dock 5–20 test compounds, and
            download figures for tomorrow&apos;s medchem meeting — without opening the full Setup form.
          </p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" onClick={() => navigate("/first-run")}>
              Start my first docking (guided)
            </button>
            <button type="button" className="secondary" onClick={() => dismissFirstRunPrompt()}>
              Not now
            </button>
            <button type="button" className="secondary" onClick={() => void skipFirstRun()}>
              Skip guided setup
            </button>
          </div>
        </div>
      )}

      {isProPlus && stationId && !wizardPending && (
        <div className="card">
          <h3>Start my first docking (guided)</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Structure → binding site → small compound set → slide-ready figures. Power users can stay on
            Setup / Run / Results.
          </p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" onClick={() => navigate("/first-run")}>
              Open guided first-run
            </button>
            {(firstRun?.completed || firstRun?.skipped) && (
              <button type="button" className="secondary" onClick={() => void replayFirstRun()}>
                Replay first-run guide
              </button>
            )}
            {firstRun?.prompt_eligible && (
              <button type="button" className="secondary" onClick={() => void skipFirstRun()}>
                Skip guided setup
              </button>
            )}
          </div>
        </div>
      )}

      {tierHint === "academic" && stationId && !wizardPending && (
        <div className="card">
          <h3>Academic quick start</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Short guided path: load the demo (or your structure), dock a small set, export a CSV.
            Publication figures and the medchem pack stay on Pro — you still have full Setup / Run /
            Results.
          </p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" onClick={() => navigate("/first-run")}>
              Start Academic guided path
            </button>
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </div>
        </div>
      )}

      {tierHint === "academic" && !stationId && (
        <div className="card">
          <h3>Academic quick start</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Create or select a station first, then use the Academic guided path (demo → dock → CSV).
          </p>
          <p style={{ marginBottom: 0 }}>
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        </div>
      )}

      {listReason.kind === "empty-can-create" && (listing?.on_disk || 0) === 0 && (
        <div className="card">
          <h3>Create your first Docking Station</h3>
          <p className="muted">
            A Docking Station is a separate project folder. Use one station per target or screening
            campaign.
          </p>
        </div>
      )}

      {listReason.kind !== "ok" && listReason.kind !== "empty-can-create" && (
        <div
          className={listReason.kind === "error" ? "error" : "card"}
          role={listReason.kind === "loading" ? "status" : undefined}
        >
          {listReason.kind === "loading" ? (
            <p className="muted" style={{ margin: 0 }}>{listReason.text}</p>
          ) : (
            <p style={{ margin: 0 }}>{listReason.text}</p>
          )}
        </div>
      )}

      <div className="card">
        {listing && !canCreate ? (
          <p className="muted" style={{ marginTop: 0 }}>
            Creating stations requires the admin role (manage_users permission).
          </p>
        ) : null}
        <div className="form-grid">
          <label>
            Station name
            <input
              placeholder="e.g. VKORC1 Screening"
              value={name}
              disabled={!listing || !canCreate}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            Description (optional)
            <input
              placeholder="Coumarin analogues vs VKORC1"
              value={description}
              disabled={!listing || !canCreate}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
        </div>
        {nameTaken && (
          <p className="error" style={{ marginTop: "0.5rem" }}>
            A folder named <code>{newStationId}</code> already exists in workspaces/. Pick a different
            name.
          </p>
        )}
        <div className="row" style={{ marginTop: "0.65rem" }}>
          <button
            type="button"
            disabled={!listing || !canCreate || !name.trim() || nameTaken}
            onClick={() => void onCreate()}
          >
            Create station
          </button>
          <button type="button" className="secondary" onClick={() => void refresh()} disabled={loading}>
            Refresh
          </button>
        </div>
      </div>
      <div className="card">
        {activeMeta?.description ? (
          <p className="muted" style={{ marginTop: 0 }}>
            Active: {String(activeMeta.description)}
          </p>
        ) : null}
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Description</th>
              <th>ID</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {stations.map((s) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td className="muted">{s.description || "—"}</td>
                <td>
                  <code>{s.id}</code>
                </td>
                <td>
                  <div className="row">
                    <button
                      type="button"
                      className={stationId === s.id ? undefined : "secondary"}
                      onClick={() => setStationId(s.id)}
                    >
                      {stationId === s.id ? "Active" : "Select"}
                    </button>
                    {canDelete && stationId === s.id && (
                      <button
                        type="button"
                        className="danger"
                        disabled={Boolean(deleteBlockers.length)}
                        onClick={() => setConfirmDelete(s.id)}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {unopenableRows.map((row) => (
              <tr key={`unopenable-${row.id}`}>
                <td className="muted">—</td>
                <td className="muted">Cannot open: {row.reason}</td>
                <td>
                  <code>{row.id}</code>
                </td>
                <td />
              </tr>
            ))}
            {!stations.length && !unopenableRows.length && (
              <tr>
                <td colSpan={4} className="muted">
                  {listReason.kind === "empty-can-create" || listReason.kind === "loading"
                    ? listReason.text
                    : "No stations to show — see the note above."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
        {deleteBlockers.length > 0 && (
          <div className="warn-banner" style={{ marginTop: "0.75rem" }}>
            Station delete is blocked: {deleteBlockers.join("; ")}
          </div>
        )}
        {confirmDelete && (
          <div className="error" style={{ marginTop: "0.75rem" }}>
            Delete project &apos;{confirmDelete}&apos; and ALL its proteins, ligands,
            and results on this PC? This cannot be undone unless you already made a
            backup zip.
            <div className="row" style={{ marginTop: "0.5rem" }}>
              <button type="button" className="danger" onClick={() => void onDelete(confirmDelete)}>
                Yes, delete
              </button>
              <button type="button" className="secondary" onClick={() => setConfirmDelete(null)}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>

      {stationId && otherStations.length > 0 && (
        <div className="card">
          <h3>Copy from another station</h3>
          <p className="muted">
            Stations keep proteins and ligands separate. Copy selected targets or compounds into{" "}
            <code>{stationId}</code> (PDB files included). Runs and docking caches are not copied.
          </p>
          <label>
            Source station
            <select
              value={transferSource}
              onChange={(e) => setTransferSource(e.target.value)}
              style={{ display: "block", marginTop: "0.35rem", minWidth: "16rem" }}
            >
              <option value="">Select source…</option>
              {otherStations.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.id})
                </option>
              ))}
            </select>
          </label>

          {inventory && (
            <div className="form-grid" style={{ marginTop: "0.85rem" }}>
              <div>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>Proteins</strong>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      setSelectedProteins(
                        selectedProteins.length === inventory.proteins.length
                          ? []
                          : inventory.proteins.map((p) => p.name),
                      )
                    }
                  >
                    {selectedProteins.length === inventory.proteins.length ? "Clear" : "Select all"}
                  </button>
                </div>
                {!inventory.proteins.length && <p className="muted">No proteins in source.</p>}
                <ul style={{ listStyle: "none", padding: 0, margin: "0.4rem 0 0" }}>
                  {inventory.proteins.map((p) => (
                    <li key={p.name}>
                      <label style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
                        <input
                          type="checkbox"
                          checked={selectedProteins.includes(p.name)}
                          onChange={() => toggleName(selectedProteins, p.name, setSelectedProteins)}
                        />
                        <span>{p.label}</span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <strong>Ligands</strong>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      setSelectedLigands(
                        selectedLigands.length === inventory.ligands.length
                          ? []
                          : inventory.ligands.map((l) => l.name),
                      )
                    }
                  >
                    {selectedLigands.length === inventory.ligands.length ? "Clear" : "Select all"}
                  </button>
                </div>
                {!inventory.ligands.length && <p className="muted">No ligands in source.</p>}
                <ul style={{ listStyle: "none", padding: 0, margin: "0.4rem 0 0" }}>
                  {inventory.ligands.map((l) => (
                    <li key={l.name}>
                      <label style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
                        <input
                          type="checkbox"
                          checked={selectedLigands.includes(l.name)}
                          onChange={() => toggleName(selectedLigands, l.name, setSelectedLigands)}
                        />
                        <span>{l.label}</span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {transferSource && (
            <div style={{ marginTop: "0.85rem" }}>
              <label style={{ display: "flex", gap: "0.45rem", alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={overwrite}
                  onChange={(e) => setOverwrite(e.target.checked)}
                />
                Overwrite existing names in this station
              </label>
              <div className="row" style={{ marginTop: "0.65rem" }}>
                <button
                  type="button"
                  disabled={transferBusy || (!selectedProteins.length && !selectedLigands.length)}
                  onClick={() => void onTransfer()}
                >
                  {transferBusy ? "Copying…" : "Copy into this station"}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {tierHint === "academic" && (
        <div className="card">
          <h3>Academic limits</h3>
          <p className="muted" style={{ margin: 0 }}>
            Vina scoring only, fpocket pocket detection. Upgrade to Pro for GNINA, PLIP, batch CSV,
            ensemble docking, and deeper analysis. See Settings → Compare plans.
          </p>
        </div>
      )}
      <div className="card">
        <h3>API key</h3>
        <p className="muted">
          Pro/Enterprise require an API key. On local React (`localhost`), the key from{" "}
          <code>.env</code> is applied automatically. Override here only if needed.
        </p>
        <div className="row">
          <input
            type="password"
            placeholder="X-API-Key"
            id="api-key-input"
          />
          <button
            type="button"
            className="secondary"
            disabled={loading}
            onClick={() => {
              // 13#6: no save-on-blur; the key is probed first, and a different
              // key also drops the previous user's identity, job and station.
              const el = document.getElementById("api-key-input") as HTMLInputElement | null;
              const value = el?.value.trim();
              if (!value) return;
              setError(null);
              void switchApiKey(value)
                .then(() => {
                  if (el) el.value = "";
                  setMsg("API key saved for this browser session.");
                  return refresh();
                })
                .catch((e) => setError(e instanceof Error ? e.message : String(e)));
            }}
          >
            Save key
          </button>
        </div>
      </div>
    </>
  );
}
