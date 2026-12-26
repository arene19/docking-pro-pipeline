import { useEffect, useMemo, useState } from "react";
import {
  api,
  type DetectedPocket,
  type MasterConfig,
  type RedockingResult,
  type SetupCapabilities,
  type ValidationChecklistResult,
} from "../api";
import { useAppState } from "../state";
import { sanitizeTargetName } from "../runConfig";
import { Tip } from "../Tip";
import { NoStationCard } from "../components/NoStationNotice";
import ErrorNotice from "../components/ErrorNotice";

function receptorStructureLabel(rec: Record<string, unknown>): string {
  const pdb = String(rec.pdb_id || "").trim();
  if (pdb) return pdb;
  const custom = String(rec.custom_pdb_path || "").trim();
  if (!custom) return "";
  return custom.replace(/\\/g, "/").split("/").pop() || custom;
}

function asTriplet(value: unknown, fallback: [number, number, number]): [number, number, number] {
  if (Array.isArray(value) && value.length === 3) {
    return [Number(value[0]) || 0, Number(value[1]) || 0, Number(value[2]) || 0];
  }
  return fallback;
}

function redockBadge(result: RedockingResult): string {
  const rmsd =
    result.rmsd_angstrom != null && Number.isFinite(Number(result.rmsd_angstrom))
      ? Number(result.rmsd_angstrom).toFixed(2)
      : null;
  const res = result.native_ligand_resname || "ligand";
  const chem = result.ligand_chemistry_source ? ` (ligand chemistry from ${result.ligand_chemistry_source})` : "";
  switch (result.status) {
    case "pass":
      return `Pass — RMSD ${rmsd} Å to crystal ${res} (< 2.0 Å)${chem}`;
    case "marginal":
      return `Marginal — RMSD ${rmsd} Å to crystal ${res} (2.0–3.0 Å)${chem}`;
    case "fail":
      return `Fail — RMSD ${rmsd} Å to crystal ${res} (> 3.0 Å)${chem}`;
    case "no_native_ligand":
      return result.detail || "No native ligand configured for redocking.";
    default:
      return result.detail || `Status: ${result.status}`;
  }
}

export function SetupPage() {
  const { stationId, tierHint } = useAppState();
  const isProPlus = tierHint !== "academic";
  const [master, setMaster] = useState<MasterConfig | null>(null);
  const [caps, setCaps] = useState<SetupCapabilities | null>(null);
  const [pdbId, setPdbId] = useState("");
  const [targetName, setTargetName] = useState("");
  const [chain, setChain] = useState("");
  const [padding, setPadding] = useState("8");
  // `unknown`, not a string: a coded failure has to reach ErrorNotice whole or
  // there is nothing left to report (#81 did the same for Run and Results).
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [focusTarget, setFocusTarget] = useState("");
  const [pocketMethod, setPocketMethod] = useState("fpocket");
  const [pockets, setPockets] = useState<DetectedPocket[]>([]);
  const [selectedPocketId, setSelectedPocketId] = useState<number | null>(null);
  const [cx, setCx] = useState("0");
  const [cy, setCy] = useState("0");
  const [cz, setCz] = useState("0");
  const [sx, setSx] = useState("20");
  const [sy, setSy] = useState("20");
  const [sz, setSz] = useState("20");
  const [useForced, setUseForced] = useState(false);
  const [ensembleEnabled, setEnsembleEnabled] = useState(false);
  const [redock, setRedock] = useState<RedockingResult | null>(null);
  const [flexResidues, setFlexResidues] = useState("");
  const [covalentResidue, setCovalentResidue] = useState("");
  const [nativeLigandRes, setNativeLigandRes] = useState("");
  const [nativeLigandChain, setNativeLigandChain] = useState("");
  const [chainMode, setChainMode] = useState<"single" | "multi" | "all">("single");
  const [chainsText, setChainsText] = useState("A");
  const [requireCofactors, setRequireCofactors] = useState(false);
  const [retainHeterogens, setRetainHeterogens] = useState(false);
  // Explicit receptor-preparation policy. "" means "inherit the project
  // default", which keeps older projects (and the legacy retain-heterogens
  // switch) behaving exactly as before.
  type PrepDisposition = "" | "keep" | "remove";
  const [prepWaters, setPrepWaters] = useState<PrepDisposition>("");
  const [prepIons, setPrepIons] = useState<PrepDisposition>("");
  const [prepCofactors, setPrepCofactors] = useState<PrepDisposition>("");
  // One switch for "this is a metalloprotein". It expands server-side to
  // prep_ions + prep_cofactors = keep, below the two dropdowns in precedence,
  // so an explicit dropdown choice still wins.
  const [keepMetalsAndCofactors, setKeepMetalsAndCofactors] = useState(false);
  const [prepPh, setPrepPh] = useState("");
  const [prepLoops, setPrepLoops] = useState(true);
  const [prepSideChains, setPrepSideChains] = useState(true);
  const [checklist, setChecklist] = useState<ValidationChecklistResult | null>(null);
  const [refLigand, setRefLigand] = useState("");

  const rows = useMemo(() => Object.entries(master?.receptors || {}), [master]);
  const focusEntry = useMemo(() => {
    if (!master || !focusTarget) return null;
    const info = master.receptors?.[focusTarget];
    return (typeof info === "object" && info ? info : {}) as Record<string, unknown>;
  }, [master, focusTarget]);

  async function load() {
    if (!stationId) return;
    setError(null);
    try {
      const [data, capabilities] = await Promise.all([
        api.getConfig(stationId),
        api.setupCapabilities(stationId),
      ]);
      setMaster(data.master);
      setCaps(capabilities);
      const names = Object.keys(data.master.receptors || {});
      setFocusTarget((prev) => (prev && names.includes(prev) ? prev : names[0] || ""));
      if (capabilities.pocket_engines.includes("p2rank")) {
        setPocketMethod((m) => (capabilities.pocket_engines.includes(m) ? m : "fpocket"));
      } else {
        setPocketMethod("fpocket");
      }
    } catch (e) {
      setError(e);
    }
  }

  useEffect(() => {
    void load();
  }, [stationId]);

  useEffect(() => {
    if (!focusEntry) {
      setPockets([]);
      setSelectedPocketId(null);
      setUseForced(false);
      setEnsembleEnabled(false);
      setRedock(null);
      setChecklist(null);
      setFlexResidues("");
      setCovalentResidue("");
      setNativeLigandRes("");
      setNativeLigandChain("");
      setChainMode("single");
      setChainsText("A");
      setRequireCofactors(false);
      setRetainHeterogens(false);
      return;
    }
    const center = asTriplet(focusEntry.force_center, [0, 0, 0]);
    const size = asTriplet(focusEntry.force_size, [20, 20, 20]);
    setCx(String(center[0]));
    setCy(String(center[1]));
    setCz(String(center[2]));
    setSx(String(size[0]));
    setSy(String(size[1]));
    setSz(String(size[2]));
    setUseForced(Boolean(focusEntry.force_center && focusEntry.force_size));
    setEnsembleEnabled(Boolean(focusEntry.ensemble_enabled));
    const flex = Array.isArray(focusEntry.flexible_residues)
      ? (focusEntry.flexible_residues as string[]).join(", ")
      : "";
    setFlexResidues(flex);
    setCovalentResidue(String(focusEntry.covalent_residue || ""));
    setNativeLigandRes(String(focusEntry.native_ligand_resname || ""));
    setNativeLigandChain(String(focusEntry.native_ligand_chain || ""));
    const mode = String(focusEntry.chain_mode || "single").toLowerCase();
    setChainMode(mode === "multi" || mode === "all" ? mode : "single");
    const chains = Array.isArray(focusEntry.chains)
      ? (focusEntry.chains as string[]).join(", ")
      : String(focusEntry.chain || "A");
    setChainsText(chains || "A");
    setRequireCofactors(Boolean(focusEntry.require_cofactors));
    setRetainHeterogens(Boolean(focusEntry.retain_heterogens));
    setPrepWaters((focusEntry.prep_waters as PrepDisposition) || "");
    setPrepIons((focusEntry.prep_ions as PrepDisposition) || "");
    setPrepCofactors((focusEntry.prep_cofactors as PrepDisposition) || "");
    setKeepMetalsAndCofactors(Boolean(focusEntry.prep_keep_metals_and_cofactors));
    setPrepPh(focusEntry.prep_ph == null ? "" : String(focusEntry.prep_ph));
    setPrepLoops(focusEntry.prep_rebuild_missing_loops !== false);
    setPrepSideChains(focusEntry.prep_complete_side_chains !== false);
    const detected = Array.isArray(focusEntry.detected_pockets)
      ? (focusEntry.detected_pockets as DetectedPocket[])
      : [];
    setPockets(detected);
    setSelectedPocketId(
      focusEntry.selected_pocket != null ? Number(focusEntry.selected_pocket) : null,
    );
    if (typeof focusEntry.pocket_method === "string") {
      setPocketMethod(focusEntry.pocket_method);
    }
    // Redock / checklist badges are session-only: do not reload persisted
    // sidecar results on open or target switch — user must re-validate.
    setRedock(null);
    setChecklist(null);
  }, [focusEntry, focusTarget, stationId]);

  if (!stationId) {
    return <NoStationCard />;
  }

  async function addTargetFromPdb(file: File | null) {
    if (!stationId || !master || !file) return;
    const stem = file.name.replace(/\.(pdb|ent)$/i, "").trim() || "Custom_Receptor";
    const requested = sanitizeTargetName(targetName.trim() || stem, "Custom_Receptor");
    setBusy(true);
    setError(null);
    try {
      const res = await api.uploadReceptor(stationId, requested, file, "structure");
      const stored = res.target || requested;
      let nextMaster = res.master;
      const prev = nextMaster.receptors?.[stored];
      const entry: Record<string, unknown> = {
        ...(typeof prev === "object" && prev ? prev : {}),
      };
      let dirty = false;
      const nextChain = chain.trim();
      if (nextChain && entry.chain !== nextChain) {
        entry.chain = nextChain;
        dirty = true;
      }
      const pad = Number(padding) || 8;
      if (entry.padding !== pad) {
        entry.padding = pad;
        dirty = true;
      }
      if (dirty) {
        const receptors = { ...(nextMaster.receptors || {}), [stored]: entry };
        const updated = await api.putConfig(stationId, { receptors });
        nextMaster = updated.master;
      }
      setMaster(nextMaster);
      setFocusTarget(stored);
      setRetainHeterogens(true);
      setMsg(
        `Added target ${stored} from ${file.name} — saved under proteins/custom/${stored}.pdb`,
      );
      setTargetName("");
      setPdbId("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function addTarget() {
    if (!stationId || !master || !targetName.trim() || !pdbId.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const fallback = `PDB_${pdbId.trim().toUpperCase()}`;
      const requested = sanitizeTargetName(targetName.trim() || fallback, fallback);
      const res = await api.fetchProtein(stationId, {
        pdb_id: pdbId.trim(),
        target_name: requested,
        padding: Number(padding) || 8,
      });
      const stored = res.target;
      let nextMaster = res.master;
      const nextChain = chain.trim();
      if (nextChain) {
        const receptors = { ...(nextMaster.receptors || {}) };
        const prev = receptors[stored];
        receptors[stored] = {
          ...(typeof prev === "object" && prev ? prev : {}),
          chain: nextChain,
        };
        const updated = await api.putConfig(stationId, { receptors });
        nextMaster = updated.master;
      }
      setMaster(nextMaster);
      setFocusTarget(stored);
      const pdbFile = `proteins/raw/${res.pdb_id}.pdb`;
      setMsg(`Added target ${stored} (${res.pdb_id}) — structure file stored as ${pdbFile}`);
      setTargetName("");
      setPdbId("");
      setChain("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function setActive(name: string, active: boolean) {
    if (!stationId || !master) return;
    const receptors = { ...(master.receptors || {}) };
    const prev = { ...(receptors[name] || {}) };
    receptors[name] = { ...prev, active };
    try {
      const updated = await api.putConfig(stationId, { receptors });
      setMaster(updated.master);
    } catch (e) {
      setError(e);
    }
  }

  async function removeTarget(name: string) {
    if (!stationId || !master) return;
    if (!window.confirm(`Remove target ${name}?`)) return;
    const receptors = { ...(master.receptors || {}) };
    delete receptors[name];
    try {
      const updated = await api.putConfig(stationId, { receptors });
      setMaster(updated.master);
      if (focusTarget === name) setFocusTarget(Object.keys(updated.master.receptors || {})[0] || "");
      setMsg(`Removed ${name}`);
    } catch (e) {
      setError(e);
    }
  }

  async function updateTargetFields(
    name: string,
    patch: Record<string, unknown>,
  ) {
    if (!stationId || !master) return;
    const receptors = { ...(master.receptors || {}) };
    const prev = { ...(receptors[name] || {}) };
    receptors[name] = { ...prev, ...patch };
    try {
      const updated = await api.putConfig(stationId, { receptors });
      setMaster(updated.master);
    } catch (e) {
      setError(e);
    }
  }

  async function detectPockets() {
    if (!stationId || !focusTarget) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.detectPockets(stationId, focusTarget, {
        method: pocketMethod,
        padding: Number(focusEntry?.padding ?? 6) || 6,
      });
      setPockets(res.pockets);
      setSelectedPocketId(res.pockets[0]?.pocket_id ?? null);
      setMsg(`Detected ${res.pockets.length} pocket(s) via ${res.method}. Select one, then Apply.`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function applyGrid(opts?: { fromPocket?: boolean; clear?: boolean }) {
    if (!stationId || !focusTarget) return;
    setBusy(true);
    setError(null);
    try {
      let updated;
      if (opts?.clear) {
        updated = await api.patchGrid(stationId, focusTarget, { clear: true });
        setUseForced(false);
        setSelectedPocketId(null);
        setMsg(`Cleared grid overrides for ${focusTarget}.`);
      } else if (opts?.fromPocket && selectedPocketId != null && pockets.length) {
        updated = await api.patchGrid(stationId, focusTarget, {
          selected_pocket: selectedPocketId,
          pocket_method: pocketMethod,
          detected_pockets: pockets,
        });
        setUseForced(true);
        setMsg(`Applied pocket ${selectedPocketId} grid for ${focusTarget}.`);
      } else {
        updated = await api.patchGrid(stationId, focusTarget, {
          force_center: [Number(cx), Number(cy), Number(cz)],
          force_size: [Number(sx), Number(sy), Number(sz)],
          use_forced_grid: useForced,
          // 14#5: the typed box is what this button applies. Sending the
          // selected pocket here made the server apply the pocket instead.
          ensemble_enabled: caps?.features.ensemble ? ensembleEnabled : undefined,
          flexible_residues: flexResidues
            .split(/[,;\s]+/)
            .map((s) => s.trim())
            .filter(Boolean),
          covalent_residue: isProPlus ? covalentResidue : undefined,
          native_ligand_resname: nativeLigandRes,
          native_ligand_chain: nativeLigandChain.trim() || null,
          chain_mode: chainMode,
          chains: chainsText
            .split(/[,;\s]+/)
            .map((s) => s.trim())
            .filter(Boolean),
          chain:
            chainMode === "single"
              ? chainsText.split(/[,;\s]+/).map((s) => s.trim()).filter(Boolean)[0] || "A"
              : undefined,
          require_cofactors: requireCofactors,
          retain_heterogens: retainHeterogens,
          prep_waters: prepWaters || undefined,
          prep_ions: prepIons || undefined,
          prep_cofactors: prepCofactors || undefined,
          prep_keep_metals_and_cofactors: keepMetalsAndCofactors,
          prep_ph: prepPh.trim() === "" ? undefined : Number(prepPh),
          prep_rebuild_missing_loops: prepLoops,
          prep_complete_side_chains: prepSideChains,
          padding: Number(focusEntry?.padding ?? padding) || undefined,
        });
        setSelectedPocketId(null);
        setMsg(`Updated grid & advanced receptor fields for ${focusTarget}.`);
      }
      setMaster(updated.master);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function onUploadPdb(file: File | null) {
    if (!stationId || !focusTarget || !file) return;
    setBusy(true);
    setError(null);
    try {
      const requested = sanitizeTargetName(focusTarget, "Custom_Receptor");
      const res = await api.uploadReceptor(stationId, requested, file, "structure");
      const stored = res.target || requested;
      let nextMaster = res.master;
      if (stored !== focusTarget && nextMaster.receptors?.[focusTarget]) {
        const receptors = { ...(nextMaster.receptors || {}) };
        const previous = receptors[focusTarget];
        const current = receptors[stored];
        receptors[stored] = {
          ...(typeof previous === "object" && previous ? previous : {}),
          ...(typeof current === "object" && current ? current : {}),
        };
        delete receptors[focusTarget];
        const updated = await api.putConfig(stationId, { receptors });
        nextMaster = updated.master;
      }
      setMaster(nextMaster);
      setFocusTarget(stored);
      setRetainHeterogens(true);
      setMsg(
        `Saved custom PDB for ${stored} under proteins/custom/${stored}.pdb (kept for docking; heterogens retained by default).`,
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function onUploadEnsemble(file: File | null) {
    if (!stationId || !focusTarget || !file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.uploadReceptor(stationId, focusTarget, file, "ensemble");
      setMaster(res.master);
      setEnsembleEnabled(true);
      setMsg(`Extracted ${res.ensemble_members?.length || 0} ensemble frame(s) for ${focusTarget}.`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function runRedock() {
    if (!stationId || !focusTarget) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.runRedocking(stationId, focusTarget);
      setRedock(result);
      setMsg(`Redocking finished: ${result.status}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function runChecklist() {
    if (!stationId || !focusTarget) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.runValidationChecklist(stationId, focusTarget, {
        ref_ligand_name: refLigand.trim() || null,
      });
      setChecklist(result);
      setMsg(
        result.overall_pass
          ? `Validation PASS for ${focusTarget}`
          : `Validation needs attention for ${focusTarget}`,
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const engines = caps?.pocket_engines?.length ? caps.pocket_engines : ["fpocket"];
  const members = Array.isArray(focusEntry?.ensemble_members)
    ? (focusEntry!.ensemble_members as string[])
    : [];
  const refOptions = Object.keys(master?.ligands || {}).filter((n) => n.endsWith("_ref"));

  return (
    <>
      <div className="hero">
        <h2>1. Setup — targets</h2>
        <p>
          Mark proteins Active to include them on the Run tab. Configure pockets, grid overrides
          {isProPlus ? ", ensemble, and redocking" : ""} below.
        </p>
      </div>
      <ErrorNotice error={error} onDismiss={() => setError(null)} />
      {msg && <div className="success">{msg}</div>}
      <div className="card">
        <div className="row">
          <input placeholder="Target name" value={targetName} onChange={(e) => setTargetName(e.target.value)} />
          <input placeholder="PDB ID" value={pdbId} onChange={(e) => setPdbId(e.target.value)} />
          <input placeholder="Chain (optional)" value={chain} onChange={(e) => setChain(e.target.value)} />
          <input
            placeholder="Padding Å"
            value={padding}
            onChange={(e) => setPadding(e.target.value)}
            style={{ width: "6rem" }}
          />
          <button type="button" onClick={() => void addTarget()}>
            Add target
          </button>
          <div className="file-field" style={{ marginBottom: 0 }}>
            <span className="file-field-label">Or add from PDB file</span>
            <input
              type="file"
              accept=".pdb,.ent"
              disabled={busy}
              onChange={(e) => {
                const f = e.target.files?.[0] || null;
                e.target.value = "";
                void addTargetFromPdb(f);
              }}
            />
            <Tip text="Creates a target from your PDB (uses Target name if set, else the filename). Stored under proteins/custom/ and kept for docking — enable Retain heterogens if you edited residues or need cofactors/metals." />
          </div>
          <button type="button" className="secondary" onClick={() => void load()}>
            Reload
          </button>
        </div>
      </div>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th className="col-active">Active</th>
              <th>Target</th>
              <th>PDB</th>
              <th>Chain</th>
              <th>Padding</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, info]) => {
              const rec = (typeof info === "object" && info ? info : {}) as Record<string, unknown>;
              const active = rec.active !== false;
              return (
                <tr key={name} className={focusTarget === name ? "row-selected" : undefined}>
                  <td className="col-active">
                    <input
                      type="checkbox"
                      checked={active}
                      onChange={(e) => void setActive(name, e.target.checked)}
                    />
                  </td>
                  <td>
                    <button type="button" className="linkish" onClick={() => setFocusTarget(name)}>
                      {name}
                    </button>
                  </td>
                  <td>
                    <input
                      className="inline-edit"
                      defaultValue={receptorStructureLabel(rec)}
                      key={`${name}-pdb-${receptorStructureLabel(rec)}`}
                      onBlur={(e) => {
                        const next = e.target.value.trim();
                        const shown = receptorStructureLabel(rec);
                        if (next === shown) return;
                        const pdb = next.toUpperCase();
                        if (pdb === String(rec.pdb_id || "").toUpperCase()) return;
                        void updateTargetFields(name, { pdb_id: next ? pdb : undefined });
                      }}
                      aria-label={`PDB for ${name}`}
                    />
                  </td>
                  <td>
                    <input
                      className="inline-edit"
                      defaultValue={String(rec.chain || "")}
                      key={`${name}-chain-${String(rec.chain || "")}`}
                      onBlur={(e) => {
                        const next = e.target.value.trim();
                        if (next === String(rec.chain || "")) return;
                        void updateTargetFields(name, { chain: next || undefined });
                      }}
                      aria-label={`Chain for ${name}`}
                    />
                  </td>
                  <td>
                    <input
                      className="inline-edit"
                      style={{ width: "4.5rem" }}
                      defaultValue={String(rec.padding ?? "")}
                      key={`${name}-pad-${String(rec.padding ?? "")}`}
                      onBlur={(e) => {
                        const next = e.target.value.trim();
                        if (next === String(rec.padding ?? "")) return;
                        void updateTargetFields(name, {
                          padding: next === "" ? undefined : Number(next) || undefined,
                        });
                      }}
                      aria-label={`Padding for ${name}`}
                    />
                  </td>
                  <td>
                    <button type="button" className="secondary" onClick={() => void removeTarget(name)}>
                      Remove
                    </button>
                  </td>
                </tr>
              );
            })}
            {!rows.length && (
              <tr>
                <td colSpan={6} className="muted">
                  No receptors yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {focusTarget && (
        <div className="card">
          <h3>
            Grid &amp; pockets — <code>{focusTarget}</code>
          </h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Auto-detect binding sites or set force_center / force_size manually.
          </p>

          <div className="row" style={{ marginBottom: "0.75rem", alignItems: "flex-end" }}>
            <div className="file-field">
              <span className="file-field-label">Custom PDB (saved to proteins/custom/)</span>
              <input
                type="file"
                accept=".pdb,.ent"
                disabled={busy}
                onChange={(e) => void onUploadPdb(e.target.files?.[0] || null)}
              />
            </div>
            {focusEntry?.custom_pdb_path ? (
              <span className="muted" style={{ alignSelf: "center" }}>
                Using: <code>{String(focusEntry.custom_pdb_path)}</code>
              </span>
            ) : null}
            <Tip text="Upload an edited PDB (residue changes, cofactors). File is saved on the station and reused for docking so prep does not discard your structure." />
          </div>

          <div className="form-grid" style={{ marginBottom: "0.75rem" }}>
            <label>
              Detection method
              <select
                value={pocketMethod}
                onChange={(e) => setPocketMethod(e.target.value)}
                disabled={busy}
              >
                {engines.map((eng) => (
                  <option key={eng} value={eng}>
                    {eng}
                  </option>
                ))}
              </select>
            </label>
            <div className="row" style={{ alignItems: "end" }}>
              <button type="button" disabled={busy} onClick={() => void detectPockets()}>
                Auto-detect binding sites
              </button>
              <Tip
                text={
                  pocketMethod === "p2rank"
                    ? "P2Rank (Pro+): score is ligandability — higher is more likely a binding site. List is ranked highest-first. Select a pocket, then Apply selected pocket to fill the docking grid. Prefer the top score unless you know another site."
                    : "fpocket: score is the pocket score — higher usually means a better cavity. List is ranked highest-first. Select a pocket, then Apply selected pocket to fill the docking grid. Prefer the top score unless you know another site."
                }
              />
            </div>
          </div>

          {pockets.length > 0 ? (
            <div className="check-list" style={{ marginBottom: "0.75rem" }}>
              <p className="muted" style={{ marginBottom: "0.4rem" }}>
                Ranked by score (higher is better){" "}
                <Tip text="Pick the pocket you want to dock into, then click Apply selected pocket. That writes center/size into the grid box above." />
              </p>
              {pockets.map((p) => {
                const c = p.center || [0, 0, 0];
                const label = `Pocket ${p.pocket_id} — score ${Number(p.score).toFixed(3)} — center (${c
                  .map((v) => Number(v).toFixed(1))
                  .join(", ")})`;
                return (
                  <label key={p.pocket_id} className="check-row">
                    <input
                      type="radio"
                      name="pocket"
                      checked={selectedPocketId === p.pocket_id}
                      onChange={() => setSelectedPocketId(p.pocket_id)}
                    />
                    {label}
                  </label>
                );
              })}
              <button
                type="button"
                disabled={busy || selectedPocketId == null}
                onClick={() => void applyGrid({ fromPocket: true })}
              >
                Apply selected pocket
              </button>
            </div>
          ) : (
            <p className="muted" style={{ marginBottom: "0.75rem" }}>
              No pockets listed yet. Run Auto-detect above — results appear here so you can select
              one and Apply. If detection finds nothing, set the grid manually below.
            </p>
          )}

          <h4>Force center (Å)</h4>
          <div className="form-grid">
            <label>
              X
              <input value={cx} onChange={(e) => setCx(e.target.value)} />
            </label>
            <label>
              Y
              <input value={cy} onChange={(e) => setCy(e.target.value)} />
            </label>
            <label>
              Z
              <input value={cz} onChange={(e) => setCz(e.target.value)} />
            </label>
          </div>
          <h4>Force size (Å)</h4>
          <div className="form-grid">
            <label>
              Size X
              <input value={sx} onChange={(e) => setSx(e.target.value)} />
            </label>
            <label>
              Size Y
              <input value={sy} onChange={(e) => setSy(e.target.value)} />
            </label>
            <label>
              Size Z
              <input value={sz} onChange={(e) => setSz(e.target.value)} />
            </label>
          </div>
          <label className="check-row" style={{ marginTop: "0.75rem" }}>
            <input
              type="checkbox"
              checked={useForced}
              onChange={(e) => setUseForced(e.target.checked)}
            />
            Use forced grid for this target
          </label>
          <div className="row" style={{ marginTop: "0.75rem" }}>
            <button type="button" disabled={busy} onClick={() => void applyGrid()}>
              Apply grid &amp; receptor overrides
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => void applyGrid({ clear: true })}>
              Clear overrides
            </button>
          </div>

          <h4 style={{ marginTop: "1.25rem" }}>
            Advanced receptor fields{" "}
            <Tip text="Flexible residues, covalent site, native ligand, chain mode, and cofactor requirements." />
          </h4>
          <div className="form-grid">
            <label>
              Chain selection
              <select
                value={chainMode}
                onChange={(e) => setChainMode(e.target.value as typeof chainMode)}
              >
                <option value="single">Single chain</option>
                <option value="multi">Multiple chains</option>
                <option value="all">All chains</option>
              </select>
            </label>
            <label>
              {chainMode === "multi" ? "Protein chains (e.g. A, B)" : "Protein chain"}
              <input
                value={chainsText}
                onChange={(e) => setChainsText(e.target.value)}
                disabled={chainMode === "all"}
                placeholder={chainMode === "multi" ? "A, B" : "A"}
              />
            </label>
            <label>
              Co-crystal ligand code
              <input
                value={nativeLigandRes}
                onChange={(e) => setNativeLigandRes(e.target.value)}
                placeholder="e.g. WAR"
              />
            </label>
            <label>
              Native ligand chain
              <input
                value={nativeLigandChain}
                onChange={(e) => setNativeLigandChain(e.target.value)}
                placeholder="optional"
              />
            </label>
            <label style={{ gridColumn: "1 / -1" }}>
              Flexible residues (optional)
              <input
                value={flexResidues}
                onChange={(e) => setFlexResidues(e.target.value)}
                placeholder="e.g. A:45, A:102"
              />
            </label>
            {isProPlus && (
              <label>
                Covalent residue (Pro+)
                <input
                  value={covalentResidue}
                  onChange={(e) => setCovalentResidue(e.target.value)}
                  placeholder="e.g. CYS145"
                />
              </label>
            )}
          </div>
          <label className="check-row" style={{ marginTop: "0.6rem" }}>
            <input
              type="checkbox"
              checked={requireCofactors}
              onChange={(e) => setRequireCofactors(e.target.checked)}
            />
            Require cofactors/metals in binding site
            <Tip text="Warn when receptor prep stripped heterogens that the pocket depends on." />
          </label>
          <label className="check-row" style={{ marginTop: "0.35rem" }}>
            <input
              type="checkbox"
              checked={retainHeterogens}
              onChange={(e) => setRetainHeterogens(e.target.checked)}
            />
            Retain heterogens / cofactors during prep
            <Tip text="Legacy all-or-nothing switch, kept for existing projects. The three dropdowns below override it per category. Click Save grid / advanced fields after changing." />
          </label>

          <label className="check-row" style={{ marginTop: "0.35rem" }}>
            <input
              type="checkbox"
              checked={keepMetalsAndCofactors}
              onChange={(e) => setKeepMetalsAndCofactors(e.target.checked)}
            />
            Keep metals and cofactors
            <Tip text="Keep the receptor's metal ions and cofactors (Zn, Mg, Mn, Fe, Ca, HEM, NAD, ...) instead of stripping them. Turn this on for a metalloprotein: docking into a site whose catalytic metal has been removed still returns a score, and that score is for the wrong pocket. Equivalent to setting both Ions/metals and Other heteroatoms below to Keep; those dropdowns still win where you set them explicitly. Buffers and cryoprotectants are still removed, and waters remain a separate choice. Click Save grid / advanced fields after changing." />
          </label>

          <h4 style={{ marginTop: "1.25rem" }}>
            Structure preparation{" "}
            <Tip text="Exactly what is done to the protein before docking. Every choice here is written into the run manifest, so a result can always be traced back to the structure it came from. Leave a dropdown on 'Project default' to inherit the project setting." />
          </h4>
          <div className="row">
            <label className="field">
              <span>
                Waters{" "}
                <Tip text="Crystallographic water. Removed by default. Keeping them can matter for a site with a conserved bridging water, but docking engines treat them as rigid obstacles." />
              </span>
              <select value={prepWaters} onChange={(e) => setPrepWaters(e.target.value as PrepDisposition)}>
                <option value="">Project default</option>
                <option value="remove">Remove</option>
                <option value="keep">Keep</option>
              </select>
            </label>
            <label className="field">
              <span>
                Ions / metals{" "}
                <Tip text="Monatomic ions such as Zn, Mg, Ca, Mn, Fe and halides. Keep these for metalloproteins — removing a catalytic metal changes the pocket the ligand sees." />
              </span>
              <select value={prepIons} onChange={(e) => setPrepIons(e.target.value as PrepDisposition)}>
                <option value="">Project default</option>
                <option value="remove">Remove</option>
                <option value="keep">Keep</option>
              </select>
            </label>
            <label className="field">
              <span>
                Other heteroatoms{" "}
                <Tip text="Cofactors, prosthetic groups and co-crystal ligands (e.g. HEM, NAD, FAD). Keep these when the pocket depends on them. Buffer and cryoprotectant residues (glycerol, PEG, sulfate) are always removed and are listed in the manifest." />
              </span>
              <select value={prepCofactors} onChange={(e) => setPrepCofactors(e.target.value as PrepDisposition)}>
                <option value="">Project default</option>
                <option value="remove">Remove</option>
                <option value="keep">Keep</option>
              </select>
            </label>
            <label className="field">
              <span>
                Protonation pH{" "}
                <Tip text="pH used when adding hydrogens to the receptor. Blank uses the project's physiological pH (7.4 by default)." />
              </span>
              <input
                type="number"
                step="0.1"
                min="0"
                max="14"
                placeholder="project default"
                value={prepPh}
                onChange={(e) => setPrepPh(e.target.value)}
              />
            </label>
          </div>
          <label className="check-row" style={{ marginTop: "0.35rem" }}>
            <input
              type="checkbox"
              checked={prepLoops}
              onChange={(e) => setPrepLoops(e.target.checked)}
            />
            Rebuild missing residues (loops)
            <Tip text="Models residues absent from the deposited coordinates. Modelled loops are predictions, not experimental data — every rebuilt gap is listed in the run manifest and raises a run warning. Turn this off to dock the deposited structure as-is." />
          </label>
          <label className="check-row" style={{ marginTop: "0.35rem" }}>
            <input
              type="checkbox"
              checked={prepSideChains}
              onChange={(e) => setPrepSideChains(e.target.checked)}
            />
            Complete missing side-chain atoms
            <Tip text="Adds heavy atoms missing from otherwise-present residues. Usually safe and recommended; the affected residues are recorded in the manifest." />
          </label>

          {caps?.features.ensemble && (
            <>
              <h4 style={{ marginTop: "1.25rem" }}>
                Ensemble docking (Pro){" "}
                <Tip text="Docks each ligand against several receptor conformers (e.g. MD frames) and keeps the best pose. Enable the checkbox, upload a ZIP with 2–20 PDB frames, then run docking as usual. Use when one static structure is not enough." />
              </h4>
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={ensembleEnabled}
                  onChange={(e) => setEnsembleEnabled(e.target.checked)}
                />
                Ensemble docking (multiple receptor conformers)
              </label>
              <div className="row" style={{ marginTop: "0.5rem" }}>
                <div className="file-field">
                  <span className="file-field-label">Upload ensemble ZIP (2–20 PDB frames)</span>
                  <input
                    type="file"
                    accept=".zip"
                    disabled={busy}
                    onChange={(e) => void onUploadEnsemble(e.target.files?.[0] || null)}
                  />
                </div>
              </div>
              {members.length > 0 && (
                <p className="muted">{members.length} frame(s) configured.</p>
              )}
            </>
          )}

          {isProPlus && (
            <>
              <h4 style={{ marginTop: "1.25rem" }}>
                Redocking validation{" "}
                <Tip text="Self-dock the native co-crystal ligand for the selected protein; pass if RMSD < 2.0 Å." />
              </h4>
              <div className="row">
                <label>
                  Protein to validate
                  <select
                    value={focusTarget}
                    onChange={(e) => setFocusTarget(e.target.value)}
                    disabled={busy || rows.length === 0}
                  >
                    {rows.map(([name]) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
                <button type="button" disabled={busy || !focusTarget} onClick={() => void runRedock()}>
                  Validate this target (redock native ligand)
                </button>
              </div>
              {redock && (
                <p className={redock.status === "pass" ? "success" : "muted"} style={{ marginTop: "0.6rem" }}>
                  {redockBadge(redock)}
                </p>
              )}
            </>
          )}

          <h4 style={{ marginTop: "1.25rem" }}>
            Validation checklist{" "}
            <Tip text="PDB availability, grid box, flexible residues, optional RMSD/contacts vs reference ligand." />
          </h4>
          <div className="row">
            <select
              value={refLigand}
              onChange={(e) => setRefLigand(e.target.value)}
              style={{ minWidth: "14rem" }}
            >
              <option value="">Auto-detect reference ligand</option>
              {refOptions.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
            <button type="button" disabled={busy} onClick={() => void runChecklist()}>
              Run validation checklist
            </button>
          </div>
          {checklist && checklist.target_name === focusTarget && (
            <div style={{ marginTop: "0.75rem" }}>
              <p className={checklist.overall_pass ? "success" : "warn-banner"}>
                Overall: {checklist.overall_pass ? "PASS" : "needs attention"}
                {checklist.ref_ligand_name ? ` (ref ${checklist.ref_ligand_name})` : ""}
              </p>
              <ul className="prep-list">
                {checklist.checks.map((c) => (
                  <li key={c.check_id}>
                    <span className={`prep-badge ${c.passed ? "ok" : c.check_id.startsWith("optional_") ? "warn" : "fail"}`}>
                      {c.passed ? "pass" : c.check_id.startsWith("optional_") ? "info" : "fail"}
                    </span>{" "}
                    <strong>{c.label}</strong>
                    {c.detail ? <div className="muted">{c.detail}</div> : null}
                  </li>
                ))}
              </ul>
              {checklist.warnings?.length > 0 && (
                <ul>
                  {checklist.warnings.map((w) => (
                    <li key={w} className="muted">
                      {w}
                    </li>
                  ))}
                </ul>
              )}
              {checklist.redocking && (
                <p className={checklist.redocking.status === "pass" ? "success" : "muted"}>
                  Setup redock: {redockBadge(checklist.redocking)}
                </p>
              )}
              {checklist.text && (
                <details style={{ marginTop: "0.5rem" }}>
                  <summary className="muted">Full validation log</summary>
                  <pre className="log-pane" style={{ maxHeight: 220 }}>
                    {checklist.text}
                  </pre>
                </details>
              )}
            </div>
          )}
        </div>
      )}
    </>
  );
}
