/** Shared helpers for building job payloads from station master config. */

import type { MasterConfig } from "./api";

export function ligandSmilesMap(
  master: MasterConfig,
  selectedIds?: Set<string> | string[],
): Record<string, string> {
  const allow =
    selectedIds == null
      ? null
      : selectedIds instanceof Set
        ? selectedIds
        : new Set(selectedIds);
  const out: Record<string, string> = {};
  for (const [id, info] of Object.entries(master.ligands || {})) {
    if (allow && !allow.has(id)) continue;
    const active =
      typeof info === "object" && info ? (info as { active?: boolean }).active !== false : true;
    if (!active && allow == null) continue;
    const smiles =
      typeof info === "string" ? info : String((info as { smiles?: string })?.smiles || "");
    if (smiles) out[id] = smiles;
  }
  return out;
}

/** Match the server target-name sanitizer (slash and other unsafe characters become underscores). */
export function sanitizeTargetName(value: string, fallback = "Custom_Receptor"): string {
  const safe = (value.trim() || fallback)
    .slice(0, 120)
    .replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "");
  return safe || fallback;
}

export function activeReceptorNames(master: MasterConfig): string[] {
  return Object.entries(master.receptors || {})
    .filter(([, info]) => {
      if (!info || typeof info !== "object") return true;
      return (info as { active?: boolean }).active !== false;
    })
    .map(([name]) => name);
}

export function activeLigandNames(master: MasterConfig): string[] {
  return Object.entries(master.ligands || {})
    .filter(([, info]) => {
      if (typeof info === "string") return Boolean(info.trim());
      if (!info || typeof info !== "object") return false;
      const row = info as { active?: boolean; smiles?: string };
      return row.active !== false && Boolean(row.smiles);
    })
    .map(([id]) => id);
}

export type ScoringEngine = "vina" | "vinardo" | "gnina";
export type ConsensusMethod = "mean_rank" | "reciprocal_rank";
export type EnsembleAggregation = "best" | "mean" | "worst";

export function readScoringEngine(value: unknown): ScoringEngine {
  if (value === "gnina") return "gnina";
  if (value === "vinardo") return "vinardo";
  return "vina";
}

export function readEnsembleAggregation(value: unknown): EnsembleAggregation {
  if (value === "best") return "best";
  if (value === "worst") return "worst";
  return "mean";
}

/**
 * Which scoring functions a consensus run docks with.
 * Vina and Vinardo: two physics-based functions that both run on CPU. GNINA is
 * GPU-edition only, so it is never added silently — pick it as the scoring
 * engine to have it contribute.
 */
export function consensusEnginesFor(form: { scoring_engine: ScoringEngine }): string[] {
  const second = form.scoring_engine === "vinardo" ? "vina" : "vinardo";
  return [form.scoring_engine, second];
}

/** Vinardo re-weights Vina's terms, so its kcal/mol are not Vina kcal/mol. */
export const SCORE_SCALE_MESSAGE =
  "Vinardo and Vina scores are not on the same scale and must never be averaged or " +
  "mixed in one ranking table. Consensus aggregates ranks, not scores.";

/**
 * Same sentence the dry run and the orchestrator return for any covalent run.
 * Covalent docking is refused on every tier in this build: its tethered protocol
 * needs an engine that can search a flexible residue with no ligand, and the
 * shipped AutoDock Vina refuses that search. See
 * docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md.
 */
export const COVALENT_UNAVAILABLE_MESSAGE =
  "Covalent docking is not available in this build. Its tethered protocol needs a " +
  "docking engine that can search a flexible residue with no ligand (AutoDock-GPU), " +
  "and this edition ships AutoDock Vina, which refuses that search, so a covalent " +
  "run cannot reach a pose. Standard (non-covalent) docking still runs, but it does " +
  "not model the covalent bond.";

/** Same sentence the dry run returns when Vinardo is combined with covalent docking. */
export const VINARDO_COVALENT_MESSAGE =
  "Vinardo scoring is not supported for covalent docking — its weights were fitted on " +
  "non-covalent complexes. Use Vina for covalent runs.";

export const DEFAULT_DOCKING = {
  docking_mode: "standard",
  exhaustiveness: 16,
  num_modes: 9,
  energy_range: 3,
  min_rmsd: 1,
  num_conformers: 20,
  random_seed: 42,
  n_cpu: 0,
  dock_timeout_s: 900,
  scoring_engine: "vina",
  cnn_scoring: "rescore",
  cnn_model: "default",
  consensus_scoring: false,
  consensus_method: "mean_rank",
  ensemble_scoring: "mean",
} as const;

export const DEFAULT_WORKFLOW = {
  physiological_protonation: true,
  protonation_dominant_only: false,
  tautomer_enum: false,
  pre_dock_filter_pains: true,
  pre_dock_filter_sa: true,
  pre_dock_max_sa: 6,
  run_enable_flexible: true,
  allow_flexible_rigid_fallback: false,
  run_enable_plip: false,
  run_force_reprotonation: false,
  run_report_current_only: true,
  results_policy: "additive",
  post_dock_enforce_hbond: false,
  required_hbond_residues: "",
  cloud_backend: "local",
  webhook_url: "",
} as const;

export type DockingForm = {
  exhaustiveness: number;
  num_modes: number;
  energy_range: number;
  min_rmsd: number;
  num_conformers: number;
  random_seed: number;
  n_cpu: number;
  dock_timeout_s: number;
  scoring_engine: ScoringEngine;
  cnn_scoring: string;
  cnn_model: string;
  docking_mode: "standard" | "covalent";
  /** Dock every ligand with a second scoring function and report a rank consensus. */
  consensus_scoring: boolean;
  consensus_method: ConsensusMethod;
  /** How ensemble receptor frames collapse to one score. */
  ensemble_scoring: EnsembleAggregation;
};

export type WorkflowForm = {
  physiological_protonation: boolean;
  protonation_dominant_only: boolean;
  tautomer_enum: boolean;
  pre_dock_filter_pains: boolean;
  pre_dock_filter_sa: boolean;
  pre_dock_max_sa: number;
  run_enable_flexible: boolean;
  allow_flexible_rigid_fallback: boolean;
  run_enable_plip: boolean;
  run_force_reprotonation: boolean;
  run_report_current_only: boolean;
  results_policy: string;
  post_dock_enforce_hbond: boolean;
  required_hbond_residues: string;
  cloud_backend: "local" | "slurm" | "aws";
  webhook_url: string;
};

export function readDockingForm(master: MasterConfig): DockingForm {
  const d = { ...DEFAULT_DOCKING, ...(master.docking_params || {}) } as Record<string, unknown>;
  return {
    exhaustiveness: Number(d.exhaustiveness ?? 16),
    num_modes: Number(d.num_modes ?? 9),
    energy_range: Number(d.energy_range ?? 3),
    min_rmsd: Number(d.min_rmsd ?? 1),
    num_conformers: Number(d.num_conformers ?? 20),
    random_seed: Number(d.random_seed ?? 42),
    n_cpu: d.n_cpu == null ? 0 : Number(d.n_cpu),
    dock_timeout_s: Number(d.dock_timeout_s ?? 900),
    scoring_engine: readScoringEngine(d.scoring_engine),
    cnn_scoring: String(d.cnn_scoring ?? "rescore"),
    cnn_model: String(d.cnn_model ?? "default") || "default",
    docking_mode: d.docking_mode === "covalent" ? "covalent" : "standard",
    consensus_scoring: Boolean(d.consensus_scoring),
    consensus_method: d.consensus_method === "reciprocal_rank" ? "reciprocal_rank" : "mean_rank",
    ensemble_scoring: readEnsembleAggregation(d.ensemble_scoring),
  };
}

export function readWorkflowForm(master: MasterConfig): WorkflowForm {
  const w = { ...DEFAULT_WORKFLOW, ...(master.workflow || {}) } as Record<string, unknown>;
  const residues = w.required_hbond_residues;
  const cloud = String(w.cloud_backend || "local").toLowerCase();
  return {
    physiological_protonation: Boolean(w.physiological_protonation ?? true),
    protonation_dominant_only: Boolean(w.protonation_dominant_only),
    tautomer_enum: Boolean(w.tautomer_enum),
    pre_dock_filter_pains: Boolean(w.pre_dock_filter_pains ?? true),
    pre_dock_filter_sa: Boolean(w.pre_dock_filter_sa ?? true),
    pre_dock_max_sa: Number(w.pre_dock_max_sa ?? 6),
    run_enable_flexible: Boolean(w.run_enable_flexible ?? true),
    allow_flexible_rigid_fallback: Boolean(w.allow_flexible_rigid_fallback ?? false),
    run_enable_plip: Boolean(w.run_enable_plip),
    run_force_reprotonation: Boolean(w.run_force_reprotonation),
    run_report_current_only: Boolean(w.run_report_current_only ?? true),
    results_policy: String(w.results_policy ?? "additive"),
    post_dock_enforce_hbond: Boolean(w.post_dock_enforce_hbond),
    required_hbond_residues: Array.isArray(residues)
      ? residues.join(", ")
      : String(residues || ""),
    cloud_backend: cloud === "slurm" || cloud === "aws" ? cloud : "local",
    webhook_url: String(w.webhook_url || ""),
  };
}

export function dockingFormToParams(form: DockingForm): Record<string, unknown> {
  return {
    exhaustiveness: form.exhaustiveness,
    num_modes: form.num_modes,
    energy_range: form.energy_range,
    min_rmsd: form.min_rmsd,
    num_conformers: form.num_conformers,
    random_seed: form.random_seed,
    n_cpu: form.n_cpu > 0 ? form.n_cpu : null,
    dock_timeout_s: form.dock_timeout_s,
    scoring_engine: form.scoring_engine,
    cnn_scoring: form.cnn_scoring,
    cnn_model: form.cnn_model || "default",
    docking_mode: form.docking_mode,
    consensus_scoring: form.consensus_scoring,
    consensus_engines: consensusEnginesFor(form),
    consensus_method: form.consensus_method,
    ensemble_scoring: form.ensemble_scoring,
  };
}

/** Same sentence dry-run returns when GNINA is combined with covalent docking. */
export const GNINA_COVALENT_MESSAGE =
  "GNINA rescoring is not supported for covalent docking.";

/** Standard mode runs whichever scoring engine is selected, including GNINA. */
export function dockingModeHelp(scoringEngine: ScoringEngine): string {
  const engine =
    scoringEngine === "gnina" ? "GNINA" : scoringEngine === "vinardo" ? "Vinardo" : "Vina";
  return `Standard: non-covalent ${engine} docking. Covalent (TCI) is not available in this build — the shipped engine cannot search the tethered conjugate, so a covalent run is refused.`;
}

/**
 * Whether this run will execute PLIP.
 * Matches ``effective_enable_plip``: H-bond enforcement with residues turns PLIP on,
 * and Academic (PLIP feature off) turns it off.
 */
export function plipWillExecute(workflow: WorkflowForm, plipAllowed: boolean): boolean {
  const residues = workflow.required_hbond_residues
    .split(/[,;\s]+/)
    .map((part) => part.trim())
    .filter(Boolean);
  let want = Boolean(workflow.run_enable_plip);
  if (workflow.post_dock_enforce_hbond && residues.length > 0 && !want) {
    want = true;
  }
  if (want && !plipAllowed) return false;
  return want;
}

/**
 * Values the Run form shows, saves, and submits.
 * Academic cannot run GNINA, covalent docking, PLIP, H-bond enforcement, or
 * tautomer enumeration, so those controls display and persist Vina, standard
 * mode, and off (the orchestrator skips them on Academic without an error).
 */
export function formsForRun(
  docking: DockingForm,
  workflow: WorkflowForm,
  isProPlus: boolean,
): { docking: DockingForm; workflow: WorkflowForm } {
  const dockingOut: DockingForm = isProPlus
    ? docking
    : {
        ...docking,
        scoring_engine: "vina",
        docking_mode: "standard",
        consensus_scoring: false,
      };
  const workflowBase: WorkflowForm = isProPlus
    ? workflow
    : {
        ...workflow,
        run_enable_plip: false,
        post_dock_enforce_hbond: false,
        tautomer_enum: false,
      };
  return {
    docking: dockingOut,
    workflow: {
      ...workflowBase,
      run_enable_plip: plipWillExecute(workflowBase, isProPlus),
    },
  };
}

export function workflowFormToParams(form: WorkflowForm): Record<string, unknown> {
  const residues = form.required_hbond_residues
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return {
    physiological_protonation: form.physiological_protonation,
    protonation_dominant_only: form.protonation_dominant_only,
    tautomer_enum: form.tautomer_enum,
    pre_dock_filter_pains: form.pre_dock_filter_pains,
    pre_dock_filter_sa: form.pre_dock_filter_sa,
    pre_dock_max_sa: form.pre_dock_max_sa,
    run_enable_flexible: form.run_enable_flexible,
    allow_flexible_rigid_fallback: form.allow_flexible_rigid_fallback,
    run_enable_plip: form.run_enable_plip,
    run_force_reprotonation: form.run_force_reprotonation,
    run_report_current_only: form.run_report_current_only,
    results_policy: form.results_policy,
    post_dock_enforce_hbond: form.post_dock_enforce_hbond,
    required_hbond_residues: residues,
    cloud_backend: form.cloud_backend || "local",
    webhook_url: String(form.webhook_url || "").trim(),
  };
}
