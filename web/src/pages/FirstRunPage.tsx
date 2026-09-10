import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  api,
  type DetectedPocket,
  type FirstRunStatus,
  type MasterConfig,
  type PubChemLookupResult,
  type PublicationFigurePlanItem,
  type StructurePreview,
} from "../api";
import { triggerDownload } from "../download";
import { StructurePreviewCard } from "../components/StructurePreviewCard";
import {
  DEFAULT_WORKFLOW,
  activeLigandNames,
  activeReceptorNames,
  dockingFormToParams,
  ligandSmilesMap,
  workflowFormToParams,
  type DockingForm,
  type WorkflowForm,
} from "../runConfig";
import { useAppState } from "../state";

const MAX_LIGANDS = 20;
const TERMINAL_STATUSES = new Set(["completed", "completed_with_errors", "failed", "cancelled", "error"]);
const FAIL_STATUSES = new Set(["failed", "cancelled", "error"]);
const SUCCESS_STATUSES = new Set(["completed", "success", "succeeded", "completed_with_errors"]);
const PRO_STEPS = [
  "Protein structure",
  "Binding area",
  "Test compounds",
  "Review & dock",
  "Download figures",
] as const;
const ACADEMIC_STEPS = [
  "Demo / structure",
  "Binding area",
  "Test compounds",
  "Review & dock",
  "Export CSV",
] as const;

/** Academic first-run defaults — Vina, no PLIP. Pro overlays GNINA + PLIP. */
const FAST_DOCKING: DockingForm = {
  docking_mode: "standard",
  exhaustiveness: 4,
  num_modes: 5,
  energy_range: 3,
  min_rmsd: 1,
  num_conformers: 10,
  random_seed: 42,
  n_cpu: 0,
  dock_timeout_s: 600,
  scoring_engine: "vina",
  cnn_scoring: "rescore",
  cnn_model: "default",
};

const FAST_WORKFLOW: WorkflowForm = {
  ...DEFAULT_WORKFLOW,
  run_enable_plip: false,
  tautomer_enum: false,
  run_enable_flexible: false,
};

function guidedDocking(isProPlus: boolean): DockingForm {
  return { ...FAST_DOCKING, scoring_engine: isProPlus ? "gnina" : "vina" };
}

function guidedWorkflow(isProPlus: boolean): WorkflowForm {
  return { ...FAST_WORKFLOW, run_enable_plip: isProPlus };
}

function parseSmilesPaste(text: string): Record<string, { smiles: string; active: boolean }> {
  const out: Record<string, { smiles: string; active: boolean }> = {};
  let auto = 1;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    let id = "";
    let smiles = "";
    if (line.includes(",")) {
      const [a, ...rest] = line.split(",");
      id = a.trim();
      smiles = rest.join(",").trim();
    } else if (line.includes("\t")) {
      const [a, ...rest] = line.split("\t");
      id = a.trim();
      smiles = rest.join("\t").trim();
    } else {
      const ws = line.match(/^([A-Za-z0-9_.-]+)\s+(\S.*)$/);
      if (ws) {
        id = ws[1];
        smiles = ws[2].trim();
      } else {
        id = `ligand_${auto++}`;
        smiles = line;
      }
    }
    if (!id || !smiles) continue;
    out[id.replace(/\s+/g, "_")] = { smiles, active: true };
    if (Object.keys(out).length >= MAX_LIGANDS) break;
  }
  return out;
}

function safeTargetName(value: string, fallback: string): string {
  const safe = (value.trim() || fallback)
    .slice(0, 120)
    .replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "");
  return safe || fallback;
}

function siteSummary(entry: Record<string, unknown> | undefined): string {
  if (!entry) return "No site set yet.";
  const center = entry.force_center;
  const size = entry.force_size;
  if (Array.isArray(center) && Array.isArray(size) && center.length >= 3 && size.length >= 3) {
    return `Search box centered near (${Number(center[0]).toFixed(1)}, ${Number(center[1]).toFixed(1)}, ${Number(center[2]).toFixed(1)}) Å · size ≈ ${Number(size[0]).toFixed(0)}×${Number(size[1]).toFixed(0)}×${Number(size[2]).toFixed(0)} Å`;
  }
  if (entry.selected_pocket != null) {
    return `Using detected pocket #${entry.selected_pocket}.`;
  }
  return "No site set yet.";
}

function suggestedWizardStep(status: FirstRunStatus): number {
  if (status.has_results) return 5;
  if (status.has_targets && status.has_binding_site && status.has_ligands) return 4;
  return Math.min(3, Math.max(1, status.suggested_step || 1));
}

type RunIssue = { step: 1 | 2 | 3 | 4; message: string };

function runIssueStep(message: string): RunIssue["step"] {
  const text = message.toLowerCase();
  if (/(ligand|compound|smiles|molecule|conformer)/.test(text)) return 3;
  if (/(binding|grid|pocket|search box|box size|center|site)/.test(text)) return 2;
  if (/(protein|receptor|structure|pdb)/.test(text)) return 1;
  return 4;
}

function beginnerStage(status: string, pipelineStatus: string, progressLabel: string | null): string {
  const technical = `${status} ${pipelineStatus} ${progressLabel || ""}`.toLowerCase();
  if (/(report|export|result|complete|success)/.test(technical)) return "preparing results";
  if (/(analy|plip|interaction|summary|rank)/.test(technical)) return "analyzing";
  if (/(dock|scor)/.test(technical)) return "docking";
  if (/(ligand|molecule|smiles|conformer|tautomer)/.test(technical)) return "preparing molecules";
  return "preparing protein";
}

function activateAddedLigands(
  before: MasterConfig,
  after: MasterConfig,
): { ligands: NonNullable<MasterConfig["ligands"]>; changed: boolean } {
  const existing = new Set(Object.keys(before.ligands || {}));
  const ligands = { ...(after.ligands || {}) };
  let changed = false;
  for (const [name, info] of Object.entries(ligands)) {
    if (existing.has(name)) continue;
    if (typeof info === "string") {
      ligands[name] = { smiles: info, active: true };
      changed = true;
    } else if (info && info.active !== true) {
      ligands[name] = { ...info, active: true };
      changed = true;
    }
  }
  return { ligands, changed };
}

function FigureChecklist({ items }: { items: PublicationFigurePlanItem[] }) {
  if (!items.length) return null;
  return (
    <ul style={{ marginTop: "0.5rem" }}>
      {items.map((item) => (
        <li key={item.id}>
          <strong>{item.ready ? "Ready" : "Waiting"}:</strong> {item.title}
          <span className="muted"> — {item.reason}</span>
        </li>
      ))}
    </ul>
  );
}

export function FirstRunPage() {
  const navigate = useNavigate();
  const { stationId, setStationId, tierHint, startTrackedJob, jobRun } = useAppState();
  const isProPlus = tierHint === "pro" || tierHint === "enterprise";
  const STEPS = isProPlus ? PRO_STEPS : ACADEMIC_STEPS;
  const stationBootstrapStarted = useRef(false);

  const [step, setStep] = useState(1);
  const [status, setStatus] = useState<FirstRunStatus | null>(null);
  const [master, setMaster] = useState<MasterConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [runIssues, setRunIssues] = useState<RunIssue[]>([]);

  const [targetName, setTargetName] = useState("My_Target");
  const [pdbId, setPdbId] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  const [pockets, setPockets] = useState<DetectedPocket[]>([]);
  const [expertPocketId, setExpertPocketId] = useState<number | null>(null);
  const [redockNote, setRedockNote] = useState<string | null>(null);

  const [smilesText, setSmilesText] = useState("");
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [presets, setPresets] = useState<Array<{ id: string; title: string; n_ligands: number }>>([]);
  const [pubChemQuery, setPubChemQuery] = useState("");
  const [pubChemResult, setPubChemResult] = useState<PubChemLookupResult | null>(null);
  const [pubChemPreview, setPubChemPreview] = useState<StructurePreview | null>(null);
  const [compoundPreviews, setCompoundPreviews] = useState<StructurePreview[]>([]);
  const [compoundPreviewError, setCompoundPreviewError] = useState<string | null>(null);
  const [compoundPreviewLoading, setCompoundPreviewLoading] = useState(false);

  const [hitRows, setHitRows] = useState<Record<string, string>[]>([]);
  const [pubFiles, setPubFiles] = useState<string[]>([]);
  const [figurePlan, setFigurePlan] = useState<PublicationFigurePlanItem[]>([]);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:sales@arenedocking.com?subject=Arene%20Docking%20Pro%20upgrade",
  );

  const receptors = useMemo(() => activeReceptorNames(master || {}), [master]);
  const primaryTarget = status?.primary_target || receptors[0] || null;
  const primaryEntry = primaryTarget
    ? ((master?.receptors || {})[primaryTarget] as Record<string, unknown> | undefined)
    : undefined;
  const ligandCount = activeLigandNames(master || {}).length;
  const appliedPocketId =
    primaryEntry?.selected_pocket == null ? null : Number(primaryEntry.selected_pocket);

  async function refresh() {
    if (!stationId) return;
    const [st, cfg] = await Promise.all([
      api.firstRunStatus(stationId),
      api.getConfig(stationId),
    ]);
    setStatus(st);
    setMaster(cfg.master);
    setStep((prev) => {
      const suggested = suggestedWizardStep(st);
      return prev === 1 && suggested > 1 ? suggested : prev;
    });
  }

  useEffect(() => {
    if (stationId || stationBootstrapStarted.current) return;
    stationBootstrapStarted.current = true;
    void (async () => {
      try {
        const listed = await api.listStations();
        const existing = listed.stations?.[0];
        if (existing) {
          setStationId(existing.id);
          setMsg(`Continuing with ${existing.name || existing.id}.`);
          return;
        }
        const created = await api.createStation("My first docking", "Created by the guided workflow");
        await api.resolveOnboarding(created.id, "empty");
        setStationId(created.id);
        setMsg("Your first docking project is ready.");
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
  }, [setStationId, stationId]);

  useEffect(() => {
    if (!stationId) return;
    let cancelled = false;
    void (async () => {
      try {
        await refresh();
        if (cancelled) return;
        if (!isProPlus) return;
        const lib = await api.listLibraryPresets(stationId);
        if (!cancelled && lib.enabled) {
          setPresets(
            (lib.presets || [])
              .filter((p) => p.n_ligands <= MAX_LIGANDS)
              .slice(0, 4)
              .map((p) => ({ id: p.id, title: p.title, n_ligands: p.n_ligands })),
          );
        }
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stationId, isProPlus]);

  useEffect(() => {
    if (isProPlus) return;
    void api
      .tierComparison()
      .then((res) => {
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, [isProPlus]);

  useEffect(() => {
    if (!stationId) return;
    if (!jobRun || jobRun.stationId !== stationId) return;
    if (!SUCCESS_STATUSES.has(jobRun.status)) return;
    setCancelling(false);
    setError(null);
    void (async () => {
      try {
        if (jobRun.runId) {
          const scr = await api.resultsExport(stationId, {
            view_scope: "selected",
            selected_run_id: jobRun.runId,
            collapse_by_parent: true,
            limit: 10,
          });
          setHitRows(
            (scr.rows || []).map((row) =>
              Object.fromEntries(
                Object.entries(row).map(([key, value]) => [
                  key,
                  value == null ? "" : String(value),
                ]),
              ),
            ),
          );
        } else {
          setHitRows([]);
        }
        await refresh();
        setStep(5);
        if (isProPlus) {
          try {
            const res = await api.generatePublicationFigures(stationId);
            setPubFiles(res.files || []);
            setFigurePlan(res.plan || []);
            setMsg(
              `Docking finished — ${res.files?.length || 0} figure(s) ready. ${res.caption || ""}`,
            );
          } catch {
            setMsg("Docking finished — generate publication figures below if they did not appear automatically.");
          }
        } else {
          setMsg("Docking finished — export your hit table (CSV).");
        }
      } catch {
        /* keep current step */
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobRun?.status, jobRun?.stationId, stationId, isProPlus]);

  useEffect(() => {
    if (!stationId) return;
    if (!jobRun || jobRun.stationId !== stationId) return;
    if (!FAIL_STATUSES.has(jobRun.status)) return;
    setCancelling(false);
    // Clear stale “Docking started…” success toast on fail/cancel.
    setMsg(null);
  }, [jobRun?.status, jobRun?.stationId, stationId]);

  useEffect(() => {
    if (!stationId || !isProPlus || step !== 5) return;
    let cancelled = false;
    void api
      .publicationFiguresPlan(stationId)
      .then((res) => {
        if (!cancelled) setFigurePlan(res.items || []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [stationId, isProPlus, step, jobRun?.status]);

  useEffect(() => {
    if (
      !jobRun?.busy ||
      TERMINAL_STATUSES.has(jobRun.status)
    ) {
      setCancelling(false);
    }
  }, [jobRun?.busy, jobRun?.status]);

  if (!stationId) {
    return (
      <div className="card">
        <h2>New docking</h2>
        <p className="muted">
          {error ? "A project could not be selected automatically." : "Preparing your docking project…"}
        </p>
        {error && <div className="error">{error}</div>}
        {error && <Link to="/stations">Choose or create a project</Link>}
      </div>
    );
  }

  async function withBusy(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function loadDemo() {
    await withBusy(async () => {
      const res = await api.resolveOnboarding(stationId!, "demo");
      if (res.master) setMaster(res.master);
      await refresh();
      setMsg("Demo project loaded — structure and sample compounds are ready.");
      setStep(2);
    });
  }

  async function addFromPdbId() {
    if (!pdbId.trim()) {
      setError("Enter a PDB ID (e.g. 1HSG).");
      return;
    }
    await withBusy(async () => {
      const res = await api.fetchProtein(stationId!, {
        pdb_id: pdbId.trim(),
        target_name: targetName.trim() || undefined,
        padding: 8,
      });
      setMaster(res.master);
      await refresh();
      const title = res.title
        ? res.title.length > 72
          ? `${res.title.slice(0, 69)}…`
          : res.title
        : res.target;
      const resolution =
        res.quality.resolution_angstrom == null
          ? ""
          : ` · ${res.quality.resolution_angstrom.toFixed(2)} Å`;
      setMsg(`Protein found — ${title} (${res.pdb_id})${resolution}.`);
      setStep(2);
    });
  }

  async function addFromUpload() {
    if (!uploadFile) {
      setError("Choose a PDB file to upload.");
      return;
    }
    await withBusy(async () => {
      const stem = uploadFile.name.replace(/\.(pdb|ent)$/i, "").trim() || "Custom_Receptor";
      const name = safeTargetName(targetName, stem);
      const res = await api.uploadReceptor(stationId!, name, uploadFile, "structure");
      setMaster(res.master);
      await refresh();
      setMsg(`Uploaded ${uploadFile.name} as ${res.target}.`);
      setStep(2);
    });
  }

  async function findBindingSite() {
    if (!primaryTarget) {
      setError("Load a protein structure first.");
      return;
    }
    await withBusy(async () => {
      const res = await api.detectPockets(stationId!, primaryTarget, {
        padding: 6,
        top_n: 3,
        download_if_missing: true,
      });
      setPockets(res.pockets || []);
      const recommendedId = res.recommended_pocket_id;
      const recommended = (res.pockets || []).find((p) => p.pocket_id === recommendedId);
      if (!res.pockets?.length) {
        setError("No pockets found — try uploading a different structure or set the site in Setup.");
        return;
      }
      if (recommended) {
        setExpertPocketId(recommended.pocket_id);
      }
      setMsg(
        recommended
          ? `Found ${res.pockets.length} candidate site(s). ${recommended.pocket_id} overlaps the native ligand or key residues — apply it below; nothing is selected automatically.`
          : `Found ${res.pockets.length} candidate site(s). Apply one below — the highest detector score is not used automatically.`,
      );
    });
  }

  async function applyDetectedPocket() {
    if (!primaryTarget || expertPocketId == null) return;
    const chosen = pockets.find((p) => p.pocket_id === expertPocketId);
    if (!chosen) {
      setError("Choose one of the detected pockets.");
      return;
    }
    await withBusy(async () => {
      const updated = await api.patchGrid(stationId!, primaryTarget, {
        selected_pocket: chosen.pocket_id,
        pocket_method: chosen.method || "fpocket",
        detected_pockets: pockets,
      });
      setMaster(updated.master);
      await refresh();
      setMsg(`Using detected pocket #${chosen.pocket_id}.`);
    });
  }

  async function checkPocket() {
    if (!primaryTarget) return;
    await withBusy(async () => {
      const res = await api.runRedocking(stationId!, primaryTarget);
      if (res.status === "skipped" || res.status === "unavailable") {
        setRedockNote(res.detail || "No co-crystal ligand available — skipped pocket check.");
        setMsg("Pocket check skipped (no co-crystal ligand on this structure).");
        return;
      }
      const rmsd =
        res.rmsd_angstrom != null && Number.isFinite(Number(res.rmsd_angstrom))
          ? ` Best pose ≈ ${Number(res.rmsd_angstrom).toFixed(2)} Å from crystal.`
          : "";
      setRedockNote(`${res.status}${rmsd} ${res.detail || ""}`.trim());
      setMsg(`Pocket check finished (${res.status}).`);
    });
  }

  async function previewPastedCompounds() {
    if (!stationId) return;
    const parsed = parseSmilesPaste(smilesText);
    const entries = Object.entries(parsed).slice(0, 8);
    if (!entries.length) {
      setCompoundPreviews([]);
      setCompoundPreviewError("Paste 1–20 SMILES (one per line, or name,smiles), then click Preview.");
      return;
    }
    setCompoundPreviewLoading(true);
    setCompoundPreviewError(null);
    const drawn: StructurePreview[] = [];
    let lastError = "";
    for (const [name, value] of entries) {
      try {
        drawn.push(await api.structurePreview(stationId!, { smiles: value.smiles, name }));
      } catch (e) {
        lastError = e instanceof Error ? e.message : String(e);
      }
    }
    setCompoundPreviews(drawn);
    if (!drawn.length && lastError) setCompoundPreviewError(lastError);
    setCompoundPreviewLoading(false);
  }

  async function saveSmiles() {
    const parsed = parseSmilesPaste(smilesText);
    const n = Object.keys(parsed).length;
    if (!n) {
      setError("Paste 1–20 SMILES (one per line, or name,smiles).");
      return;
    }
    await withBusy(async () => {
      const result = await api.validateAddLigands(
        stationId!,
        Object.entries(parsed).map(([name, value]) => ({ name, smiles: value.smiles })),
      );
      setMaster(result.master);
      await refresh();
      setMsg(`Saved ${n} test compound(s).`);
    });
  }

  async function searchPubChem() {
    if (!pubChemQuery.trim()) {
      setError("Enter a PubChem compound name or CID.");
      return;
    }
    await withBusy(async () => {
      const result = await api.lookupPubChem(stationId!, pubChemQuery.trim());
      setPubChemResult(result);
      setPubChemPreview(null);
      try {
        setPubChemPreview(
          await api.structurePreview(stationId!, {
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
    });
  }

  async function addPubChemLigand() {
    if (!pubChemResult) return;
    await withBusy(async () => {
      const result = await api.validateAddLigands(stationId!, [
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
      await refresh();
      setMsg(`Added ${result.added[0].name} as an active ligand.`);
    });
  }

  async function importCsv() {
    if (!csvFile) {
      setError("Choose a small CSV (ligand_id,smiles).");
      return;
    }
    await withBusy(async () => {
      const before = master || {};
      const res = await api.importLigandCsv(stationId!, csvFile);
      const activated = activateAddedLigands(before, res.master);
      const next =
        activated.changed
          ? (await api.putConfig(stationId!, { ligands: activated.ligands })).master
          : res.master;
      setMaster(next);
      await refresh();
      setMsg(`Imported ${res.added} compound(s)${res.skipped ? ` (${res.skipped} skipped)` : ""}.`);
    });
  }

  async function applyPreset(presetId: string) {
    await withBusy(async () => {
      const before = master || {};
      const res = await api.applyLibraryPreset(stationId!, presetId);
      const activated = activateAddedLigands(before, res.master);
      const next =
        activated.changed
          ? (await api.putConfig(stationId!, { ligands: activated.ligands })).master
          : res.master;
      setMaster(next);
      await refresh();
      setMsg(`Loaded preset (+${res.added} compounds).`);
    });
  }

  async function runFastDock() {
    if (!master || !primaryTarget) {
      setRunIssues([{ step: 1, message: "Choose a protein structure." }]);
      setError("Docking needs a protein structure.");
      return;
    }
    const ligands = ligandSmilesMap(master);
    const ids = Object.keys(ligands);
    if (!ids.length) {
      setRunIssues([{ step: 3, message: "Add at least one valid test compound." }]);
      setError("Add 5–20 test compounds first.");
      return;
    }
    if (ids.length > MAX_LIGANDS) {
      setRunIssues([
        { step: 3, message: `Keep this first run to ${MAX_LIGANDS} compounds or fewer.` },
      ]);
      setError(`This guide docks at most ${MAX_LIGANDS} compounds. Trim the list or use the Run tab.`);
      return;
    }
    await withBusy(async () => {
      setRunIssues([]);
      const dockingForm = guidedDocking(isProPlus);
      const workflowForm = guidedWorkflow(isProPlus);
      const docking_params = dockingFormToParams(dockingForm);
      const workflow = workflowFormToParams(workflowForm);
      await api.putConfig(stationId!, {
        docking_params: { ...(master.docking_params || {}), ...docking_params },
        workflow: { ...(master.workflow || {}), ...workflow },
      });
      const receptorInfo = {
        ...((master.receptors || {})[primaryTarget] as Record<string, unknown>),
        active: true,
      };
      const payload = {
        station_id: stationId,
        ligands,
        receptor_name: primaryTarget,
        receptor_info: receptorInfo,
        receptors: { [primaryTarget]: receptorInfo },
        docking_params,
        workflow,
        project_name: master.project_name || "First docking",
        enable_plip: isProPlus,
        enable_flexible: false,
        force_reprotonation: false,
        report_current_only: true,
      };
      const preflight = await api.runPreflight(stationId!, {
        tautomer_enum: false,
        n_cpu: FAST_DOCKING.n_cpu,
      });
      const preflightErrors: string[] = [];
      if (preflight.pipeline_lock.active) {
        preflightErrors.push(
          preflight.pipeline_lock.message ||
            "Another docking run is active. Wait for it to finish or cancel it.",
        );
      }
      if (!preflight.onboarding.has_active_targets) {
        preflightErrors.push("The protein is not active. Return to Protein structure and select it.");
      }
      if (!status?.has_binding_site) {
        preflightErrors.push("No binding area is set. Return to Binding area and find a site.");
      }
      if (!preflight.onboarding.has_active_ligands) {
        preflightErrors.push("No valid active compounds were found. Return to Test compounds.");
      }
      if (preflight.duplicates.length) {
        preflightErrors.push(
          `Duplicate compounds found: ${preflight.duplicates
            .map((item) => item.names.join(", "))
            .join("; ")}. Remove duplicates before this first run.`,
        );
      }
      if (preflightErrors.length) {
        setRunIssues(
          preflightErrors.map((message) => ({ step: runIssueStep(message), message })),
        );
        throw new Error("Preflight found items to fix before docking.");
      }
      const dry = await api.dryRun(payload);
      if (!dry.ok) {
        const messages = dry.errors || dry.messages || ["Validation could not complete."];
        setRunIssues(messages.map((message) => ({ step: runIssueStep(message), message })));
        throw new Error("Validation found items to fix before docking.");
      }
      const job = await api.submitJob({ ...payload, run_validation: true });
      startTrackedJob(job.job_id, stationId);
      setMsg(
        isProPlus
          ? "Docking started with GNINA CNN scoring and PLIP contacts so ranking plots and interaction figures can be generated when it finishes."
          : "Docking started with fast Vina defaults (small set, quicker settings). Full production screens use the Run tab.",
      );
    });
  }

  async function loadHits() {
    await withBusy(async () => {
      const runId = jobRun?.stationId === stationId ? jobRun.runId : null;
      if (!runId) {
        throw new Error("No just-finished run is selected. Open full Results and choose a run.");
      }
      const scr = await api.resultsExport(stationId!, {
        view_scope: "selected",
        selected_run_id: runId,
        collapse_by_parent: true,
        limit: 10,
      });
      setHitRows((scr.rows || []).map((row) => Object.fromEntries(
        Object.entries(row).map(([key, value]) => [key, value == null ? "" : String(value)]),
      )));
      setMsg(scr.total ? `Showing top ${scr.rows.length} of ${scr.total} hit(s) from this run.` : "No results yet.");
    });
  }

  async function makeFigures() {
    await withBusy(async () => {
      const res = await api.generatePublicationFigures(stationId!);
      setPubFiles(res.files || []);
      if (res.plan) setFigurePlan(res.plan);
      setMsg(`Figures ready (${res.files?.length || 0}). ${res.caption || ""}`);
    });
  }

  async function downloadMethods() {
    await withBusy(async () => {
      const { blob, filename } = await api.downloadMethods(stationId!);
      setMsg(triggerDownload(blob, filename));
    });
  }

  async function downloadHitsCsv() {
    await withBusy(async () => {
      const runId = jobRun?.stationId === stationId ? jobRun.runId : null;
      if (!runId) throw new Error("No just-finished run is selected.");
      const { blob, filename } = await api.downloadReportCsv(stationId!, "selected", runId);
      setMsg(triggerDownload(blob, filename));
    });
  }

  async function downloadPubFile(filename: string) {
    await withBusy(async () => {
      const url = await api.fetchResultsAsset(stationId!, "publication", filename);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      setMsg(`Downloaded ${filename}`);
    });
  }

  async function downloadMedchemPack() {
    await withBusy(async () => {
      const runId = jobRun?.stationId === stationId ? jobRun.runId : null;
      if (!runId) throw new Error("No just-finished run is selected.");
      const { blob, filename } = await api.downloadMedchemPackZip(
        stationId!,
        "selected",
        runId,
      );
      setMsg(triggerDownload(blob, filename));
    });
  }

  async function finishGuide() {
    await withBusy(async () => {
      await api.firstRunAction(stationId!, "complete");
      await refresh();
      setMsg("Guided docking complete — you can reopen it anytime from Settings or Projects.");
    });
  }

  async function skipGuide() {
    await withBusy(async () => {
      await api.firstRunAction(stationId!, "skip");
      navigate("/stations");
    });
  }

  const jobBusy = Boolean(jobRun?.busy && jobRun.stationId === stationId);
  const progressLine = jobBusy && jobRun
    ? `${cancelling ? "Cancelling… · " : ""}${beginnerStage(
        jobRun.status,
        jobRun.pipelineStatus,
        jobRun.progressLabel,
      )}${
        jobRun?.etaSeconds != null
          ? ` · ~${Math.max(1, Math.round(jobRun.etaSeconds / 60))} min left`
          : ""
      }`
    : null;

  return (
    <>
      <div className="hero">
        <h2>New docking</h2>
        <p>
          {isProPlus
            ? "A guided path from a protein on the internet to ranked CNN figures and contact maps. The project is saved on this computer automatically. Settings stay modest so the first run finishes; use Advanced Run for a full campaign."
            : "A guided path from a demo or your structure to a ranked CSV result. The project is saved on this computer automatically."}
        </p>
        {!isProPlus && (
          <p className="muted" style={{ marginBottom: 0 }}>
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        )}
      </div>

      {error && <div className="error">{error}</div>}
      {runIssues.length > 0 && (
        <div className="error">
          <strong>Fix these items, then choose Dock now again:</strong>
          <ul style={{ marginBottom: 0 }}>
            {runIssues.map((issue, index) => (
              <li key={`${issue.step}-${index}`}>
                <button type="button" className="linkish" onClick={() => setStep(issue.step)}>
                  Step {issue.step}
                </button>
                : {issue.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {msg && <div className="success">{msg}</div>}

      {jobRun &&
        !jobRun.busy &&
        jobRun.jobId &&
        jobRun.stationId === stationId &&
        TERMINAL_STATUSES.has(jobRun.status) && (
          <div
            className={
              jobRun.status === "completed"
                ? "success"
                : jobRun.status === "completed_with_errors"
                  ? "warn-banner"
                  : "error"
            }
          >
            {jobRun.status === "completed" && (
              <>
                Docking completed successfully.{" "}
                {jobRun.runId && (
                  <Link to={`/results?mode=beginner&runId=${encodeURIComponent(jobRun.runId)}`}>
                    View this run’s results
                  </Link>
                )}
              </>
            )}
            {jobRun.status === "completed_with_errors" && (
              <>
                Job {jobRun.jobId} finished with errors
                {jobRun.error ? `: ${jobRun.error}` : "."} Check Results and the live log.
              </>
            )}
            {(jobRun.status === "failed" || jobRun.status === "error") && (
              <>Docking could not finish. Open Troubleshooting details below for the error and logs.</>
            )}
            {jobRun.status === "cancelled" && (
              <>Docking was cancelled. Open Troubleshooting details below for more information.</>
            )}
          </div>
        )}

      {jobRun?.stationId === stationId && jobRun.jobId && (
        <details className="card">
          <summary className="muted">Troubleshooting details</summary>
          <p className="muted">
            Job <code>{jobRun.jobId}</code> · technical status <code>{jobRun.status}</code>
            {jobRun.runId ? <> · run <code>{jobRun.runId}</code></> : null}
          </p>
          {jobRun.error && <div className="error">{jobRun.error}</div>}
          <p>
            <Link to="/run">Open detailed job and live log</Link>
            {" · "}
            <Link to="/settings">Open diagnostics</Link>
          </p>
          {jobRun.logs.length > 0 && (
            <pre style={{ maxHeight: 220, overflow: "auto", whiteSpace: "pre-wrap" }}>
              {jobRun.logs.slice(-12).join("\n")}
            </pre>
          )}
        </details>
      )}

      <div className="card">
        <div className="row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
          {STEPS.map((label, i) => {
            const n = i + 1;
            const active = step === n;
            return (
              <button
                key={label}
                type="button"
                className={active ? undefined : "secondary"}
                disabled={busy}
                onClick={() => setStep(n)}
              >
                {n}. {label}
              </button>
            );
          })}
        </div>
        <p className="muted" style={{ marginBottom: 0 }}>
          Project <code>{stationId}</code>
          {status?.completed ? " · guide completed" : status?.skipped ? " · guide skipped" : ""}
          {" · "}
          <button type="button" className="secondary" disabled={busy} onClick={() => void skipGuide()}>
            Skip guided setup
          </button>
        </p>
      </div>

      {step === 1 && (
        <div className="card">
          <h3>1. Choose a protein structure</h3>
          <p className="muted">
            Start with the ready-made example, or add your own structure.
          </p>
          {status?.has_targets && (
            <p className="success">
              Structure ready ({receptors.join(", ") || primaryTarget}). Continue to the binding site.
            </p>
          )}
          <div>
            <strong>Recommended for a first try</strong>
            <p className="muted">Load an example protein and sample compounds.</p>
            <button type="button" disabled={busy} onClick={() => void loadDemo()}>
              Use the example
            </button>
          </div>
          <details style={{ marginTop: "1rem" }}>
            <summary>Use my own protein structure</summary>
            <div className="form-grid" style={{ marginTop: "0.75rem" }}>
              <div>
                <strong>Upload a structure file</strong>
                <label>
                  Protein name
                  <input value={targetName} onChange={(e) => setTargetName(e.target.value)} />
                </label>
                <input
                  type="file"
                  accept=".pdb,.ent"
                  onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                />
                <button type="button" disabled={busy} onClick={() => void addFromUpload()}>
                  Add structure
                </button>
              </div>
              <div>
                <strong>Use a known PDB ID</strong>
                <label>
                  Protein name
                  <input value={targetName} onChange={(e) => setTargetName(e.target.value)} />
                </label>
                <label>
                  PDB ID
                  <input
                    placeholder="e.g. 1HSG"
                    value={pdbId}
                    onChange={(e) => setPdbId(e.target.value)}
                  />
                </label>
                <button type="button" disabled={busy} onClick={() => void addFromPdbId()}>
                  Add structure
                </button>
              </div>
            </div>
          </details>
          <div className="row" style={{ marginTop: "0.85rem" }}>
            <button
              type="button"
              disabled={busy || !status?.has_targets}
              onClick={() => setStep(2)}
              title={!status?.has_targets ? "Load a structure first" : undefined}
            >
              Continue
            </button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="card">
          <h3>2. Choose the binding area</h3>
          <p className="muted">
            Let Arene find the most likely pocket. Full controls remain in Advanced Setup.
          </p>
          {!primaryTarget && (
            <p className="error">No structure yet — go back to step 1.</p>
          )}
          <p>
            <strong>Site:</strong> {siteSummary(primaryEntry)}
          </p>
          {pockets.length > 0 && (
            <p className="muted">
              Detected {pockets.length} pocket(s)
              {pockets[0] ? ` · top score ${Number(pockets[0].score).toFixed(2)}` : ""}.
            </p>
          )}
          {pockets.length > 1 && (
            <details style={{ marginBottom: "0.75rem" }}>
              <summary className="muted">Expert: choose a different detected pocket</summary>
              <div className="row" style={{ marginTop: "0.5rem", flexWrap: "wrap" }}>
                <select
                  aria-label="Detected pocket"
                  value={expertPocketId ?? pockets[0].pocket_id}
                  onChange={(e) => setExpertPocketId(Number(e.target.value))}
                >
                  {pockets.map((pocket, index) => (
                    <option key={pocket.pocket_id} value={pocket.pocket_id}>
                      #{pocket.pocket_id} · rank {index + 1} · score {Number(pocket.score).toFixed(2)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy || expertPocketId == null || expertPocketId === appliedPocketId}
                  onClick={() => void applyDetectedPocket()}
                >
                  Use selected pocket
                </button>
              </div>
            </details>
          )}
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" disabled={busy || !primaryTarget} onClick={() => void findBindingSite()}>
              Find the binding area
            </button>
            <button
              type="button"
              disabled={busy || !status?.has_binding_site}
              onClick={() => setStep(3)}
              title={!status?.has_binding_site ? "Find a binding site first" : undefined}
            >
              Continue
            </button>
          </div>
          {redockNote && <p className="muted">{redockNote}</p>}
          <details style={{ marginTop: "0.75rem" }}>
            <summary className="muted">Optional scientific check</summary>
            <p className="muted">
              If this structure contains a known bound molecule, compare a predicted pose with that
              known position.
            </p>
            <button
              type="button"
              className="secondary"
              disabled={busy || !primaryTarget || !status?.can_redock}
              title={
                !status?.can_redock
                  ? "No known bound molecule is available for this structure"
                  : undefined
              }
              onClick={() => void checkPocket()}
            >
              Check this area
            </button>
          </details>
        </div>
      )}

      {step === 3 && (
        <div className="card">
          <h3>3. Add test compounds</h3>
          <p className="muted">
            Add up to 20 compounds. New compounds are switched on automatically.
          </p>
          <p>
            Library: <strong>{ligandCount}</strong> active compound(s)
            {ligandCount > MAX_LIGANDS ? ` (guide limit ${MAX_LIGANDS})` : ""}.
          </p>
          <div style={{ marginBottom: "1rem" }}>
            <strong>Search PubChem by name or CID</strong>
            <div className="row" style={{ marginTop: "0.4rem", flexWrap: "wrap" }}>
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
              <div style={{ marginTop: "0.6rem" }}>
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
          <label>
            Paste SMILES (one per line, or name,smiles)
            <textarea
              rows={6}
              value={smilesText}
              onChange={(e) => setSmilesText(e.target.value)}
              placeholder={"aspirin,CC(=O)OC1=CC=CC=C1C(=O)O\nwarfarin_S,CC(=O)C[C@@H](c1ccccc1)C2=C(c3ccccc3OC2=O)O"}
              style={{ width: "100%", fontFamily: "ui-monospace, monospace" }}
            />
          </label>
          <div className="row" style={{ marginTop: "0.5rem", flexWrap: "wrap" }}>
            <button type="button" className="secondary" disabled={busy} onClick={() => void previewPastedCompounds()}>
              Preview
            </button>
            <button type="button" disabled={busy} onClick={() => void saveSmiles()}>
              Save compounds
            </button>
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
            />
            <button type="button" className="secondary" disabled={busy} onClick={() => void importCsv()}>
              Import CSV
            </button>
          </div>
          <StructurePreviewCard
            id="arene-ligand-preview"
            previews={compoundPreviews}
            loading={compoundPreviewLoading}
            error={compoundPreviewError}
            empty="Paste SMILES, then click Preview. Up to 8 structures are drawn here."
          />
          {presets.length > 0 && (
            <div style={{ marginTop: "0.75rem" }}>
              <strong>Tiny presets</strong>
              <div className="row" style={{ flexWrap: "wrap", marginTop: "0.35rem" }}>
                {presets.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => void applyPreset(p.id)}
                  >
                    {p.title} ({p.n_ligands})
                  </button>
                ))}
              </div>
            </div>
          )}
          <div className="row" style={{ marginTop: "1rem", flexWrap: "wrap" }}>
            <button
              type="button"
              disabled={
                busy ||
                !status?.has_binding_site ||
                ligandCount < 1 ||
                ligandCount > MAX_LIGANDS
              }
              title={
                !status?.has_binding_site
                  ? "Set a binding site first"
                  : ligandCount < 1
                    ? "Add test compounds first"
                    : ligandCount > MAX_LIGANDS
                      ? `Trim to ≤${MAX_LIGANDS} for this guide`
                      : undefined
              }
              onClick={() => setStep(4)}
            >
              Review docking
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => setStep(5)}
            >
              {isProPlus ? "Skip to figures" : "Skip to export"}
            </button>
          </div>
          <details style={{ marginTop: "0.75rem" }}>
            <summary className="muted">Compound input help</summary>
            <p className="muted">
              SMILES is a one-line text description of a molecule. A CSV should contain
              <code> ligand_id,smiles</code>. Large libraries belong in Advanced Ligands and Run.
            </p>
          </details>
        </div>
      )}

      {step === 4 && (
        <div className="card">
          <h3>4. Review & dock</h3>
          <p className="muted">
            Review uses the scoring engine and PLIP setting from this project, not the product
            tier. A Pro license does not by itself turn GNINA or PLIP on.
          </p>
          <dl className="review-list">
            <div>
              <dt>Protein</dt>
              <dd>{primaryTarget || "Not selected"}</dd>
            </div>
            <div>
              <dt>Binding area</dt>
              <dd>{siteSummary(primaryEntry)}</dd>
            </div>
            <div>
              <dt>Active compounds</dt>
              <dd>{ligandCount}</dd>
            </div>
            <div>
              <dt>Engine</dt>
              <dd>
                {String(
                  (master?.docking_params as { scoring_engine?: string } | undefined)?.scoring_engine
                    || guidedDocking(isProPlus).scoring_engine,
                )}
                {` · exhaustiveness ${FAST_DOCKING.exhaustiveness} · ${FAST_DOCKING.num_modes} poses`}
                {` · PLIP ${(master?.workflow as { run_enable_plip?: boolean } | undefined)?.run_enable_plip ?? guidedWorkflow(isProPlus).run_enable_plip ? "on" : "off"}`}
              </dd>
            </div>
            <div>
              <dt>Expected output</dt>
              <dd>
                {isProPlus
                  ? "Hit table, CNN heatmap, ranked-per-target bars (rank within one protein only), PLIP fingerprint/heatmap, chemical space, methods text"
                  : "A ranked hit table and downloadable CSV"}
              </dd>
            </div>
          </dl>
          <div className="row" style={{ marginTop: "1rem", flexWrap: "wrap" }}>
            <button
              type="button"
              disabled={
                busy ||
                jobBusy ||
                !status?.has_binding_site ||
                ligandCount < 1 ||
                ligandCount > MAX_LIGANDS
              }
              onClick={() => void runFastDock()}
            >
              {jobBusy ? (cancelling ? "Cancelling…" : "Docking…") : "Dock now"}
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => setStep(3)}>
              Back to compounds
            </button>
            {jobBusy && jobRun?.jobId && (
              <button
                type="button"
                className="danger"
                disabled={busy || cancelling}
                onClick={() => {
                  void (async () => {
                    try {
                      setCancelling(true);
                      await api.cancelJob(jobRun.jobId);
                      setMsg("Cancelling… waiting for the job to stop.");
                    } catch (err) {
                      setError(err instanceof Error ? err.message : String(err));
                      setCancelling(false);
                    }
                  })();
                }}
              >
                {cancelling ? "Cancelling…" : "Cancel docking"}
              </button>
            )}
          </div>
          {jobBusy && (
            <p className="muted">
              Current stage: <strong>{progressLine}</strong>. You can leave this page while it runs.
            </p>
          )}
          <details style={{ marginTop: "0.75rem" }}>
            <summary className="muted">Advanced settings</summary>
            <p className="muted">
              {isProPlus
                ? "GNINA cnn_scoring=rescore · exhaustiveness 4 · 5 poses · PLIP on · flexible docking off. Use Advanced Run for production settings."
                : `Vina scoring · exhaustiveness ${FAST_DOCKING.exhaustiveness} · ${FAST_DOCKING.num_modes} poses · flexible docking and PLIP off. Use Advanced Run for production settings.`}
            </p>
          </details>
        </div>
      )}

      {step === 5 && (
        <div className="card">
          <h3>{isProPlus ? "5. Download your results" : "5. Export your results"}</h3>
          <p className="muted">
            {isProPlus
              ? "Top hits plus CNN ranking plots, PLIP contact maps, and methods text. CNN scores rank ligands within one protein only — they are not measured Kd values. This was still a first run, not a validated lead campaign."
              : "Download your hit table for analysis. Publication figures and the medchem pack require Pro."}
          </p>
          <div className="row" style={{ flexWrap: "wrap" }}>
            <button type="button" disabled={busy} onClick={() => void loadHits()}>
              Refresh top hits
            </button>
            {isProPlus && (
              <button type="button" disabled={busy} onClick={() => void makeFigures()}>
                Generate publication figures
              </button>
            )}
            {isProPlus && (
              <button type="button" className="secondary" disabled={busy} onClick={() => void downloadMethods()}>
                Download methods line
              </button>
            )}
            <button type="button" className="secondary" disabled={busy} onClick={() => void downloadHitsCsv()}>
              Download hit table (CSV)
            </button>
            {isProPlus && (
              <button type="button" className="secondary" disabled={busy} onClick={() => void downloadMedchemPack()}>
                Download medchem pack (ZIP)
              </button>
            )}
            {jobRun?.runId && (
              <Link to={`/results?mode=beginner&runId=${encodeURIComponent(jobRun.runId)}`}>
                View this run’s result summary
              </Link>
            )}
            <Link to="/results">Open full Results</Link>
            {!isProPlus && <a href={upgradeUrl}>Upgrade for figures — contact sales</a>}
          </div>
          {hitRows.length > 0 && (
            <table style={{ marginTop: "0.85rem" }}>
              <thead>
                <tr>
                  <th>Compound</th>
                  <th>Score</th>
                  <th>Target</th>
                </tr>
              </thead>
              <tbody>
                {hitRows.slice(0, 8).map((row, i) => (
                  <tr key={`${row.ligand || row.ligand_id || i}`}>
                    <td>{row.Ligand_ID || row.ligand || row.ligand_id || "—"}</td>
                    <td>{row.Docking_Score_kcal_mol || row.affinity || row.vina_affinity || row.score || "—"}</td>
                    <td>{row.Target || row.target || row.receptor || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {isProPlus && <FigureChecklist items={figurePlan} />}
          {isProPlus && pubFiles.length > 0 && (
            <ul style={{ marginTop: "0.75rem" }}>
              {pubFiles.map((f) => (
                <li key={f}>
                  <button
                    type="button"
                    className="linkish"
                    disabled={busy}
                    onClick={() => void downloadPubFile(f)}
                  >
                    Download {f}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="row" style={{ marginTop: "1rem" }}>
            <button type="button" disabled={busy} onClick={() => void finishGuide()}>
              Finish guided docking
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => navigate("/stations")}>
              View projects
            </button>
          </div>
        </div>
      )}
    </>
  );
}
