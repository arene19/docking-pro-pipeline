import { Fragment, useEffect, useMemo, useState } from "react";
import { api, type MasterConfig, type PubChemLookupResult, type StructurePreview } from "../api";
import { LigandThumb, StructurePreviewCard } from "../components/StructurePreviewCard";
import { useAppState } from "../state";
import { Tip } from "../Tip";

type LigandRow = { smiles?: string; active?: boolean; warhead?: string };

function ligandInfo(info: Record<string, unknown> | string | undefined): LigandRow {
  if (typeof info === "string") return { smiles: info, active: true, warhead: "" };
  if (!info || typeof info !== "object") return { smiles: "", active: true, warhead: "" };
  return {
    smiles: String(info.smiles || ""),
    active: info.active !== false,
    warhead: String(info.warhead || ""),
  };
}

export function LigandsPage() {
  const { stationId, tierHint } = useAppState();
  const isProPlus = tierHint !== "academic";
  const [master, setMaster] = useState<MasterConfig | null>(null);
  const [batchText, setBatchText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pubChemQuery, setPubChemQuery] = useState("");
  const [pubChemResult, setPubChemResult] = useState<PubChemLookupResult | null>(null);

  const [presetsEnabled, setPresetsEnabled] = useState(false);
  const [disclaimer, setDisclaimer] = useState("");
  const [presets, setPresets] = useState<
    Array<{ id: string; title: string; description: string; n_ligands: number }>
  >([]);
  const [presetId, setPresetId] = useState("");

  const [stereoBase, setStereoBase] = useState("");
  const [stereoSmiles, setStereoSmiles] = useState("");
  const [maxIso, setMaxIso] = useState(16);

  const [tautBase, setTautBase] = useState("");
  const [tautSmiles, setTautSmiles] = useState("");
  const [maxTaut, setMaxTaut] = useState(3);
  const [tautRows, setTautRows] = useState<Array<{ name: string; smiles: string }>>([]);

  const [cacheAll, setCacheAll] = useState(false);
  const [cacheLigand, setCacheLigand] = useState("");
  const [clearInput, setClearInput] = useState(false);
  const [clearDocked, setClearDocked] = useState(false);
  const [clearCsv, setClearCsv] = useState(false);
  const [cacheConfirm, setCacheConfirm] = useState(false);
  const [archiveFiles, setArchiveFiles] = useState<string[]>([]);
  const [archivePreviewError, setArchivePreviewError] = useState<string | null>(null);

  const [covalentEnabled, setCovalentEnabled] = useState(false);
  const [warheadChoices, setWarheadChoices] = useState<string[]>([""]);
  const [dockingMode, setDockingMode] = useState("standard");

  const [rsMode, setRsMode] = useState<"pair" | "single">("pair");
  const [rsBase, setRsBase] = useState("");
  const [rsSmiles, setRsSmiles] = useState("");
  const [rsActive, setRsActive] = useState(false);
  const [rsOverwrite, setRsOverwrite] = useState(false);
  const [rsPreview, setRsPreview] = useState<
    Array<{ name: string; suffix: string; stereocenters: string; smiles: string }>
  >([]);
  const [rsWarnings, setRsWarnings] = useState<string[]>([]);
  const [formPreviews, setFormPreviews] = useState<StructurePreview[]>([]);
  const [formPreviewError, setFormPreviewError] = useState<string | null>(null);
  const [formPreviewLoading, setFormPreviewLoading] = useState(false);
  const [pubChemPreview, setPubChemPreview] = useState<StructurePreview | null>(null);
  const [tautPreviews, setTautPreviews] = useState<StructurePreview[]>([]);
  const [tautPreviewError, setTautPreviewError] = useState<string | null>(null);
  const [tautPreviewLoading, setTautPreviewLoading] = useState(false);
  const [tautFromLib, setTautFromLib] = useState("");
  const [tablePreviewName, setTablePreviewName] = useState("");
  const [tablePreview, setTablePreview] = useState<StructurePreview | null>(null);
  const [tablePreviewError, setTablePreviewError] = useState<string | null>(null);
  const [tablePreviewLoading, setTablePreviewLoading] = useState(false);

  const rows = useMemo(() => Object.entries(master?.ligands || {}), [master]);
  const ligandNames = useMemo(() => rows.map(([id]) => id).sort(), [rows]);
  const DISPLAY_CAP = 500;
  const displayedRows = useMemo(() => rows.slice(0, DISPLAY_CAP), [rows]);
  const showWarhead = covalentEnabled && dockingMode === "covalent";

  async function load() {
    if (!stationId) return;
    try {
      const [data, presetInfo, archive, warheads] = await Promise.all([
        api.getConfig(stationId),
        api.listLibraryPresets(stationId),
        api.archivePreview(stationId).then(
          (preview) => ({ ok: true as const, files: preview.files || [] }),
          (err: unknown) => ({
            ok: false as const,
            files: [] as string[],
            error: err instanceof Error ? err.message : String(err),
          }),
        ),
        api.listWarheads(stationId).catch(() => ({
          choices: [] as string[],
          presets: [],
          covalent_enabled: false,
        })),
      ]);
      setMaster(data.master);
      setDockingMode(String(data.master.docking_params?.docking_mode || "standard"));
      setPresetsEnabled(presetInfo.enabled);
      setDisclaimer(presetInfo.disclaimer);
      setPresets(presetInfo.presets);
      setPresetId((prev) => prev || presetInfo.presets[0]?.id || "");
      setArchiveFiles(archive.files || []);
      setArchivePreviewError(archive.ok ? null : archive.error || "Could not load archive preview");
      setCovalentEnabled(warheads.covalent_enabled);
      setWarheadChoices(["", ...(warheads.choices || [])]);
      const names = Object.keys(data.master.ligands || {}).sort();
      setCacheLigand((prev) => (prev && names.includes(prev) ? prev : names[0] || ""));
      const first = names[0];
      const firstSmiles = first
        ? ligandInfo(data.master.ligands?.[first] as LigandRow | string).smiles || ""
        : "";
      setTautFromLib((prev) => (prev && names.includes(prev) ? prev : first || ""));
      setTautBase((prev) => (prev.trim() ? prev : first || prev));
      setTautSmiles((prev) => (prev.trim() ? prev : firstSmiles));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void load();
  }, [stationId]);

  if (!stationId) return <div className="card">Select a station first.</div>;

  async function importBatch() {
    if (!stationId || !batchText.trim()) return;
    const entries: Array<{ name: string; smiles: string }> = [];
    for (const line of batchText.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const parts = trimmed.split(/[,\t]/);
      if (parts.length < 2) continue;
      const id = parts[0].trim();
      const smi = parts.slice(1).join(",").trim();
      if (!id || !smi || id.toLowerCase() === "ligand_id") continue;
      entries.push({ name: id, smiles: smi });
    }
    if (!entries.length) {
      setError("No ligand_id,smiles rows found.");
      return;
    }
    try {
      const updated = await api.validateAddLigands(stationId, entries);
      setMaster(updated.master);
      setBatchText("");
      setMsg(
        entries.length > DISPLAY_CAP
          ? `Imported ${entries.length} ligands (table shows first ${DISPLAY_CAP}). Prefer Run → Batch for large screens.`
          : `Imported ${entries.length} ligands.`,
      );
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function searchPubChem() {
    if (!stationId || !pubChemQuery.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.lookupPubChem(stationId, pubChemQuery.trim());
      setPubChemResult(result);
      setPubChemPreview(null);
      try {
        setPubChemPreview(
          await api.structurePreview(stationId, {
            smiles: result.isomeric_smiles || result.canonical_smiles,
            name: result.name,
            source: "pubchem",
            pubchem_cid: result.cid,
          }),
        );
      } catch {
        setPubChemPreview(null);
      }
      setMsg(`Found ${result.name} (PubChem CID ${result.cid}). Review it before adding.`);
    } catch (e) {
      setPubChemResult(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function addPubChemLigand() {
    if (!stationId || !pubChemResult) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.validateAddLigands(stationId, [
        {
          name: pubChemResult.name,
          smiles: pubChemResult.isomeric_smiles,
          source: "pubchem",
          pubchem_cid: pubChemResult.cid,
        },
      ]);
      setMaster(result.master);
      setPubChemResult(null);
      setPubChemPreview(null);
      setMsg(`Added ${result.added[0].name} as an active ligand.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function importCsvFile(file: File | null) {
    if (!stationId || !file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.importLigandCsv(stationId, file);
      setMaster(res.master);
      const warn = res.warnings?.length ? ` Warnings: ${res.warnings.slice(0, 3).join("; ")}` : "";
      const errNote = res.errors?.length ? ` (${res.errors.length} parse error(s))` : "";
      const large =
        res.added >= DISPLAY_CAP
          ? ` Large import (${res.added}) — table shows first ${DISPLAY_CAP} rows.`
          : "";
      setMsg(
        `CSV import: added ${res.added}, skipped ${res.skipped} existing ID(s)${errNote}.${warn}${large}`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function setActive(id: string, active: boolean) {
    if (!stationId || !master) return;
    const ligands = { ...(master.ligands || {}) };
    const prev = ligandInfo(ligands[id] as LigandRow | string);
    ligands[id] = { ...prev, active };
    try {
      const updated = await api.putConfig(stationId, { ligands });
      setMaster(updated.master);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function setWarhead(id: string, warhead: string) {
    if (!stationId || !master) return;
    const ligands = { ...(master.ligands || {}) };
    const prev = ligandInfo(ligands[id] as LigandRow | string);
    ligands[id] = { ...prev, warhead: warhead || undefined };
    try {
      const updated = await api.putConfig(stationId, { ligands });
      setMaster(updated.master);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function updateLigandSmiles(id: string, smiles: string) {
    if (!stationId || !master) return;
    const ligands = { ...(master.ligands || {}) };
    const prev = ligandInfo(ligands[id] as LigandRow | string);
    ligands[id] = { ...prev, smiles };
    try {
      const updated = await api.putConfig(stationId, { ligands });
      setMaster(updated.master);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function removeLigand(id: string) {
    if (!stationId || !master) return;
    if (!window.confirm(`Remove ligand ${id}?`)) return;
    const ligands = { ...(master.ligands || {}) };
    delete ligands[id];
    try {
      const updated = await api.putConfig(stationId, { ligands });
      setMaster(updated.master);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function previewTableLigand(name: string, smiles: string) {
    if (!stationId) return;
    if (tablePreviewName === name) {
      setTablePreviewName("");
      setTablePreview(null);
      setTablePreviewError(null);
      setTablePreviewLoading(false);
      return;
    }
    setTablePreviewName(name);
    setTablePreview(null);
    setTablePreviewError(null);
    setTablePreviewLoading(true);
    try {
      const drawn = smiles.trim()
        ? await api.structurePreview(stationId, { name, smiles })
        : await api.savedLigandPreview(stationId, name, true);
      setTablePreview(drawn);
    } catch (e) {
      setTablePreviewError(e instanceof Error ? e.message : String(e));
    } finally {
      setTablePreviewLoading(false);
    }
  }

  async function onUploadStructures(file: File | null) {
    if (!stationId || !file) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.uploadStructures(stationId, file);
      setMaster(res.master);
      const errNote = res.errors?.length ? ` (${res.errors.length} parse warning(s))` : "";
      setMsg(`Added ${res.added} structure(s) from ${file.name}${errNote}.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function applyPreset() {
    if (!stationId || !presetId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.applyLibraryPreset(stationId, presetId);
      setMaster(res.master);
      setMsg(`Added ${res.added} ligand(s) from preset; skipped ${res.skipped} duplicate ID(s).`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function loadFormPreviews(
    rows: Array<{ name: string; smiles: string }>,
  ) {
    if (!stationId) return;
    setFormPreviewLoading(true);
    setFormPreviewError(null);
    const drawn: StructurePreview[] = [];
    let lastError = "";
    for (const row of rows) {
      try {
        drawn.push(await api.structurePreview(stationId, { smiles: row.smiles, name: row.name }));
      } catch (e) {
        lastError = e instanceof Error ? e.message : String(e);
      }
    }
    setFormPreviews(drawn);
    if (!drawn.length && lastError) setFormPreviewError(lastError);
    setFormPreviewLoading(false);
  }

  async function previewRs() {
    if (!stationId || !rsSmiles.trim()) {
      setFormPreviews([]);
      setFormPreviewError("Paste a SMILES first. Preview draws that structure — it does not invent a molecule from the name.");
      return;
    }
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const inputRow = {
        name: rsBase.trim(),
        suffix: "",
        stereocenters: "",
        smiles: rsSmiles.trim(),
      };
      await loadFormPreviews([{ name: inputRow.name, smiles: inputRow.smiles }]);
      if (rsMode === "pair") {
        if (!rsBase.trim()) {
          setRsPreview([inputRow]);
          setRsWarnings([]);
          setError("Base name is required to preview an R/S pair. The structure above is still the pasted SMILES.");
          return;
        }
        const res = await api.enantiomerPair(stationId, {
          base_name: rsBase.trim(),
          smiles: rsSmiles.trim(),
          persist: false,
        });
        setRsPreview(res.rows);
        setRsWarnings(res.warnings || []);
        await loadFormPreviews(res.rows);
      } else {
        setRsPreview([inputRow]);
        setRsWarnings([]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function addRs() {
    if (!stationId || !rsBase.trim() || !rsSmiles.trim()) return;
    setBusy(true);
    setError(null);
    try {
      if (rsMode === "pair") {
        const res = await api.enantiomerPair(stationId, {
          base_name: rsBase.trim(),
          smiles: rsSmiles.trim(),
          persist: true,
          active: rsActive,
          overwrite: rsOverwrite,
        });
        if (res.master) setMaster(res.master);
        setRsPreview(res.rows);
        setRsWarnings(res.warnings || []);
        setMsg(`Added ${res.rows.map((r) => r.name).join(" and ")}.`);
        await loadFormPreviews(res.rows);
      } else {
        if (!master) return;
        const ligands = { ...(master.ligands || {}) };
        const name = rsBase.trim();
        if (ligands[name] && !rsOverwrite) {
          throw new Error(`${name} already exists.`);
        }
        ligands[name] = { smiles: rsSmiles.trim(), active: rsActive };
        const updated = await api.putConfig(stationId, { ligands });
        setMaster(updated.master);
        setMsg(`Added ${name}.`);
        await loadFormPreviews([{ name, smiles: rsSmiles.trim() }]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function expandStereo() {
    if (!stationId || !stereoBase.trim() || !stereoSmiles.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.expandStereoisomers(stationId, {
        base_name: stereoBase.trim(),
        smiles: stereoSmiles.trim(),
        max_isomers: maxIso,
        persist: true,
      });
      if (res.master) setMaster(res.master);
      setMsg(`Added ${res.added} stereoisomer(s).`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function pickTautomerLigand(id: string) {
    setTautFromLib(id);
    if (!id || !master) return;
    const info = ligandInfo(master.ligands?.[id] as LigandRow | string);
    setTautBase(id);
    setTautSmiles(info.smiles || "");
    setTautPreviewError(null);
  }

  async function previewTaut() {
    if (!stationId) return;
    const smiles = tautSmiles.trim();
    const base = tautBase.trim() || tautFromLib.trim() || "ligand";
    if (!smiles) {
      setTautRows([]);
      setTautPreviews([]);
      setTautPreviewError("Paste a SMILES or choose a library ligand, then click Preview tautomers.");
      return;
    }
    if (!tautBase.trim()) setTautBase(base);
    setBusy(true);
    setError(null);
    setMsg(null);
    setTautPreviewError(null);
    setTautPreviewLoading(true);
    try {
      const res = await api.previewTautomers(stationId, {
        base_name: base,
        smiles,
        max_tautomers: maxTaut,
      });
      setTautRows(res.rows || []);
      const drawn: StructurePreview[] = [];
      let lastError = "";
      for (const row of res.rows || []) {
        try {
          drawn.push(await api.structurePreview(stationId, { smiles: row.smiles, name: row.name }));
        } catch (e) {
          lastError = e instanceof Error ? e.message : String(e);
        }
      }
      setTautPreviews(drawn);
      if (!drawn.length && lastError) setTautPreviewError(lastError);
      setMsg(`Previewed ${(res.rows || []).length} tautomer(s).`);
    } catch (e) {
      const detail = e instanceof Error ? e.message : String(e);
      setTautRows([]);
      setTautPreviews([]);
      setTautPreviewError(detail);
      setError(detail);
    } finally {
      setBusy(false);
      setTautPreviewLoading(false);
    }
  }

  async function addTautomers() {
    if (!stationId || !tautRows.length) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.applyTautomers(stationId, tautRows);
      setMaster(res.master);
      setMsg(`Added ${res.added} tautomer(s) to the library.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function clearCache() {
    if (!stationId) return;
    if (!cacheConfirm) {
      setError("Check the confirmation box first.");
      return;
    }
    if (!clearInput && !clearDocked && !clearCsv) {
      setError("Select at least one cache category.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.clearLigandCache(stationId, {
        all: cacheAll,
        ligand_ids: cacheAll ? undefined : [cacheLigand],
        clear_input: clearInput,
        clear_docked: clearDocked,
        clear_csv_rows: clearCsv,
      });
      setMsg(
        res.cleared.length
          ? `Cleared ${res.cleared.length} item(s) across ${res.ligand_count} ligand(s).`
          : "Nothing to clear — cache was already empty.",
      );
      if (res.errors.length) setError(res.errors.join("; "));
      setCacheConfirm(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function doStartFresh() {
    if (!stationId) return;
    if (!window.confirm("Archive previous results and start fresh?")) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.startFresh(stationId);
      setMsg(`Archived to ${res.archive_name} (${res.manifest.length} file(s)).`);
      const preview = await api.archivePreview(stationId);
      setArchiveFiles(preview.files || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-arene-page="ligands">
      <div className="hero">
        <h2>2. Ligands</h2>
        <p>
          Mark ligands Active for the Run tab selector. Upload SDF/MOL2, load screening presets, or
          expand stereo/tautomers
          {isProPlus ? "" : " (Pro+)"}.
        </p>
      </div>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}
      <div className="card">
        <h3>Search PubChem by name or CID</h3>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <input
            value={pubChemQuery}
            onChange={(e) => setPubChemQuery(e.target.value)}
            placeholder="e.g. aspirin or 2244"
          />
          <button type="button" className="secondary" disabled={busy} onClick={() => void searchPubChem()}>
            Search PubChem
          </button>
        </div>
        {pubChemResult && (
          <div style={{ marginTop: "0.7rem" }}>
            <p>
              <strong>{pubChemResult.name}</strong> · CID {pubChemResult.cid}
            </p>
            <p className="muted">
              Canonical: <code>{pubChemResult.canonical_smiles}</code>
              <br />
              Isomeric: <code>{pubChemResult.isomeric_smiles}</code>
            </p>
            <button type="button" disabled={busy} onClick={() => void addPubChemLigand()}>
              Add active ligand
            </button>
            {pubChemPreview && (
              <StructurePreviewCard
                previews={[pubChemPreview]}
                empty="PubChem structure will appear here."
              />
            )}
          </div>
        )}
      </div>

      <div className="card">
        <h3>Add from SMILES</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Generate a named R/S pair from a chiral SMILES, or add a single ligand with preview.
        </p>
        <div className="row">
          <label className="check-row">
            <input
              type="radio"
              checked={rsMode === "pair"}
              onChange={() => setRsMode("pair")}
            />
            R/S enantiomer pair
          </label>
          <label className="check-row">
            <input
              type="radio"
              checked={rsMode === "single"}
              onChange={() => setRsMode("single")}
            />
            Single ligand
          </label>
        </div>
        <div className="form-grid" style={{ marginTop: "0.6rem" }}>
          <label>
            {rsMode === "pair" ? "Base name (no _R/_S suffix)" : "Ligand name"}
            <input
              placeholder={rsMode === "pair" ? "m_nitro" : "my_compound"}
              value={rsBase}
              onChange={(e) => setRsBase(e.target.value)}
            />
          </label>
          <label className="check-row" style={{ alignSelf: "end" }}>
            <input type="checkbox" checked={rsActive} onChange={(e) => setRsActive(e.target.checked)} />
            Mark as Active
          </label>
          <label className="check-row" style={{ alignSelf: "end" }}>
            <input
              type="checkbox"
              checked={rsOverwrite}
              onChange={(e) => setRsOverwrite(e.target.checked)}
            />
            Overwrite if name exists
          </label>
        </div>
        <label style={{ display: "block", marginTop: "0.6rem" }}>
          <span className="muted">SMILES</span>
          <textarea
            rows={3}
            value={rsSmiles}
            onChange={(e) => setRsSmiles(e.target.value)}
            style={{ width: "100%", marginTop: "0.35rem", fontFamily: "ui-monospace, monospace" }}
          />
        </label>
        <div className="row" style={{ marginTop: "0.6rem" }}>
          <button type="button" className="secondary" disabled={busy} onClick={() => void previewRs()}>
            Preview
          </button>
          <button type="button" disabled={busy} onClick={() => void addRs()}>
            {rsMode === "pair" ? "Generate & add R/S pair" : "Add single ligand"}
          </button>
        </div>
        <StructurePreviewCard
          id="arene-ligand-preview"
          previews={formPreviews}
          loading={formPreviewLoading}
          error={formPreviewError}
        />
        {rsWarnings.map((w) => (
          <p key={w} className="warn-text">
            {w}
          </p>
        ))}
        {rsPreview.length > 0 && (
          <table style={{ marginTop: "0.75rem" }}>
            <thead>
              <tr>
                <th>Name</th>
                {rsMode === "pair" && <th>Suffix</th>}
                {rsMode === "pair" && <th>Stereocenters</th>}
                <th>SMILES</th>
              </tr>
            </thead>
            <tbody>
              {rsPreview.map((r) => (
                <tr key={r.name}>
                  <td>{r.name}</td>
                  {rsMode === "pair" && <td>{r.suffix}</td>}
                  {rsMode === "pair" && <td>{r.stereocenters}</td>}
                  <td>
                    <code>{r.smiles}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h3>Batch paste (ligand_id,smiles)</h3>
        <textarea
          rows={5}
          value={batchText}
          onChange={(e) => setBatchText(e.target.value)}
          placeholder={"LIG1,CCO\nLIG2,c1ccccc1"}
          style={{ width: "100%", fontFamily: "ui-monospace, monospace" }}
        />
        <div className="row" style={{ marginTop: "0.6rem" }}>
          <button type="button" onClick={() => void importBatch()}>
            Import batch
          </button>
        </div>
      </div>

      <div className="card" hidden aria-hidden="true" data-legacy-batch-csv="true">
        <h3>Batch CSV upload (legacy)</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Upload a CSV with ligand_id,smiles columns into the library. For queued screening, use Run →
          Batch.
        </p>
        <input
          type="file"
          accept=".csv,text/csv"
          disabled={busy}
          onChange={(e) => void importCsvFile(e.target.files?.[0] || null)}
        />
      </div>

      <div className="card">
        <h3>SDF / MOL2 library upload</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          One structure per SDF entry; MOL2 single or multi-entry.
        </p>
        <input
          type="file"
          accept=".sdf,.mol,.mol2"
          disabled={busy}
          onChange={(e) => void onUploadStructures(e.target.files?.[0] || null)}
        />
      </div>

      <div className="card">
        <h3>Library screening presets {presetsEnabled ? "" : "(Pro+)"}</h3>
        {presetsEnabled ? (
          <>
            <p className="muted" style={{ marginTop: 0 }}>
              {disclaimer}
            </p>
            <div className="row">
              <select value={presetId} onChange={(e) => setPresetId(e.target.value)} disabled={busy}>
                {presets.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title} ({p.n_ligands})
                  </option>
                ))}
              </select>
              <button type="button" disabled={busy || !presetId} onClick={() => void applyPreset()}>
                Add ligands to library
              </button>
            </div>
            {presets.find((p) => p.id === presetId)?.description && (
              <p className="muted">{presets.find((p) => p.id === presetId)?.description}</p>
            )}
          </>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            Demo mini-libraries (fragment-like, drug-like, diversity POC) unlock on Pro+.
          </p>
        )}
      </div>

      {isProPlus && (
        <>
          <div className="card">
            <h3>
              Expand stereoisomers{" "}
              <Tip text="Enumerate all 2^n tetrahedral stereoisomers, even if stereo is already assigned, and add them to the library." />
            </h3>
            <div className="form-grid">
              <label>
                Base name
                <input
                  placeholder="analog_01"
                  value={stereoBase}
                  onChange={(e) => setStereoBase(e.target.value)}
                />
              </label>
              <label>
                Max isomers
                <input
                  type="number"
                  min={2}
                  max={64}
                  value={maxIso}
                  onChange={(e) => setMaxIso(Number(e.target.value) || 16)}
                />
              </label>
            </div>
            <label style={{ display: "block", marginTop: "0.6rem" }}>
              <span className="muted">SMILES</span>
              <textarea
                rows={3}
                value={stereoSmiles}
                onChange={(e) => setStereoSmiles(e.target.value)}
                style={{ width: "100%", marginTop: "0.35rem", fontFamily: "ui-monospace, monospace" }}
              />
            </label>
            <div className="row" style={{ marginTop: "0.6rem" }}>
              <button type="button" disabled={busy} onClick={() => void expandStereo()}>
                Expand stereoisomers
              </button>
            </div>
          </div>

          <div className="card">
            <h3>
              Preview tautomers{" "}
              <Tip text="Preview tautomer forms, then add them to the library. Run-time enumeration is under Run → Workflow." />
            </h3>
            <p className="muted" style={{ marginTop: 0 }}>
              Pick a library ligand or paste SMILES, then click Preview tautomers.
            </p>
            {ligandNames.length > 0 && (
              <label style={{ display: "block", marginBottom: "0.6rem" }}>
                <span className="muted">Library ligand</span>
                <select
                  value={tautFromLib}
                  disabled={busy}
                  onChange={(e) => pickTautomerLigand(e.target.value)}
                  style={{ width: "100%", marginTop: "0.35rem" }}
                >
                  <option value="">Custom SMILES</option>
                  {ligandNames.map((id) => (
                    <option key={id} value={id}>
                      {id}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="form-grid">
              <label>
                Base name
                <input
                  placeholder="analog_01"
                  value={tautBase}
                  onChange={(e) => setTautBase(e.target.value)}
                />
              </label>
              <label>
                Max tautomers
                <input
                  type="number"
                  min={1}
                  max={8}
                  value={maxTaut}
                  onChange={(e) => setMaxTaut(Number(e.target.value) || 3)}
                />
              </label>
            </div>
            <label style={{ display: "block", marginTop: "0.6rem" }}>
              <span className="muted">SMILES</span>
              <textarea
                rows={3}
                value={tautSmiles}
                onChange={(e) => {
                  setTautFromLib("");
                  setTautSmiles(e.target.value);
                }}
                placeholder="CC(=O)CC(c1ccccc1)c1c(O)c2ccccc2oc1=O"
                style={{ width: "100%", marginTop: "0.35rem", fontFamily: "ui-monospace, monospace" }}
              />
            </label>
            <div className="row" style={{ marginTop: "0.6rem" }}>
              <button type="button" className="secondary" disabled={busy} onClick={() => void previewTaut()}>
                Preview tautomers
              </button>
              <button type="button" disabled={busy || !tautRows.length} onClick={() => void addTautomers()}>
                Add tautomers to library
              </button>
            </div>
            <StructurePreviewCard
              previews={tautPreviews}
              loading={tautPreviewLoading}
              error={tautPreviewError}
              empty="Tautomer drawings appear here after Preview."
            />
            {tautRows.length > 0 && (
              <table style={{ marginTop: "0.75rem" }}>
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>SMILES</th>
                  </tr>
                </thead>
                <tbody>
                  {tautRows.map((r) => (
                    <tr key={r.name}>
                      <td>{r.name}</td>
                      <td>
                        <code>{r.smiles}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}

      <div className="card">
        {showWarhead && (
          <p className="muted" style={{ marginTop: 0 }}>
            Covalent mode is on — set a warhead per ligand (acrylamide, chloroacetamide, or custom).
          </p>
        )}
        <p className="muted" style={{ marginTop: 0 }}>
          Showing {Math.min(displayedRows.length, rows.length)} of {rows.length} ligand
          {rows.length === 1 ? "" : "s"}
          {rows.length > DISPLAY_CAP ? ` (capped at ${DISPLAY_CAP} for responsiveness)` : ""}.
        </p>
        <table>
          <thead>
            <tr>
              <th className="col-active">Active</th>
              <th>Structure</th>
              <th>ID</th>
              <th>SMILES</th>
              {showWarhead && <th>Warhead</th>}
              <th />
            </tr>
          </thead>
          <tbody>
            {displayedRows.map(([id, info]) => {
              const row = ligandInfo(info as LigandRow | string);
              const previewOpen = tablePreviewName === id;
              return (
                <Fragment key={id}>
                  <tr className={previewOpen ? "arene-preview-selected" : undefined}>
                    <td className="col-active">
                      <input
                        type="checkbox"
                        checked={row.active !== false}
                        onChange={(e) => void setActive(id, e.target.checked)}
                      />
                    </td>
                    <td className="arene-structure-cell">
                      {stationId ? <LigandThumb stationId={stationId} name={id} smiles={row.smiles} /> : "—"}
                    </td>
                    <td>{id}</td>
                    <td>
                      <input
                        className="inline-edit"
                        defaultValue={row.smiles}
                        key={`${id}-smi-${row.smiles}`}
                        onBlur={(e) => {
                          const next = e.target.value.trim();
                          if (next === row.smiles) return;
                          void updateLigandSmiles(id, next);
                        }}
                        aria-label={`SMILES for ${id}`}
                        style={{ minWidth: "14rem", fontFamily: "ui-monospace, monospace" }}
                      />
                    </td>
                    {showWarhead && (
                      <td>
                        <select
                          value={row.warhead || ""}
                          onChange={(e) => void setWarhead(id, e.target.value)}
                        >
                          {warheadChoices.map((w) => (
                            <option key={w || "none"} value={w}>
                              {w || "(none)"}
                            </option>
                          ))}
                        </select>
                      </td>
                    )}
                    <td>
                      <div className="row" style={{ flexWrap: "nowrap" }}>
                        <button
                          type="button"
                          className="secondary arene-row-preview"
                          title="Show the 2D structure under this ligand"
                          aria-expanded={previewOpen}
                          onClick={() => void previewTableLigand(id, row.smiles || "")}
                        >
                          Preview
                        </button>
                        <button type="button" className="secondary" onClick={() => void removeLigand(id)}>
                          Remove
                        </button>
                      </div>
                    </td>
                  </tr>
                  {previewOpen && (
                    <tr className="arene-row-preview-detail">
                      <td colSpan={showWarhead ? 6 : 5}>
                        <div className="arene-row-preview-mount">
                          <div className="row" style={{ justifyContent: "space-between" }}>
                            <strong>Structure preview: {tablePreviewName}</strong>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => {
                                setTablePreviewName("");
                                setTablePreview(null);
                                setTablePreviewError(null);
                              }}
                            >
                              Close preview
                            </button>
                          </div>
                          <StructurePreviewCard
                            compact
                            previews={tablePreview ? [tablePreview] : []}
                            loading={tablePreviewLoading}
                            error={tablePreviewError}
                            empty="Drawing this ligand…"
                          />
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {!rows.length && (
              <tr>
                <td colSpan={showWarhead ? 6 : 5} className="muted">
                  No ligands yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h3>Clear ligand cache</h3>
        <div className="row">
          <label className="check-row">
            <input type="radio" checked={!cacheAll} onChange={() => setCacheAll(false)} />
            Single ligand
          </label>
          <label className="check-row">
            <input type="radio" checked={cacheAll} onChange={() => setCacheAll(true)} />
            All ligands in library
          </label>
        </div>
        <div className="row" style={{ marginTop: "0.5rem" }}>
          <select
            value={cacheLigand}
            onChange={(e) => setCacheLigand(e.target.value)}
            disabled={cacheAll || !ligandNames.length}
          >
            {ligandNames.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
            {!ligandNames.length && <option value="">(no ligands)</option>}
          </select>
        </div>
        <div className="row" style={{ marginTop: "0.5rem" }}>
          <label className="check-row">
            <input type="checkbox" checked={clearInput} onChange={(e) => setClearInput(e.target.checked)} />
            Input cache (SDF + PDBQT)
          </label>
          <label className="check-row">
            <input type="checkbox" checked={clearDocked} onChange={(e) => setClearDocked(e.target.checked)} />
            Docked poses
          </label>
          <label className="check-row">
            <input type="checkbox" checked={clearCsv} onChange={(e) => setClearCsv(e.target.checked)} />
            Screening CSV rows
          </label>
        </div>
        <label className="check-row" style={{ marginTop: "0.5rem" }}>
          <input
            type="checkbox"
            checked={cacheConfirm}
            onChange={(e) => setCacheConfirm(e.target.checked)}
          />
          I want to clear cache for {cacheAll ? "all ligands" : cacheLigand || "…"}
        </label>
        <div className="row" style={{ marginTop: "0.6rem" }}>
          <button type="button" disabled={busy} onClick={() => void clearCache()}>
            Clear selected cache
          </button>
        </div>
      </div>

      <div className="card">
        <h3>Start Fresh — archive previous results</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Moves screening CSVs and summary artifacts into{" "}
          <code>results/archive/run_…</code>. {archiveFiles.length} file(s) currently archivable.
        </p>
        {archivePreviewError && <p className="error-text">{archivePreviewError}</p>}
        <button
          type="button"
          disabled={busy || !archiveFiles.length}
          title={
            archiveFiles.length
              ? "Archive current results and clear the workspace for a new run"
              : archivePreviewError || "Nothing to archive yet — run docking first"
          }
          onClick={() => void doStartFresh()}
        >
          Archive Results &amp; Start Fresh
        </button>
        {!archiveFiles.length && !archivePreviewError && (
          <p className="muted" style={{ marginBottom: 0 }}>
            Button stays disabled until there are screening/summary files to archive.
          </p>
        )}
      </div>
    </div>
  );
}
