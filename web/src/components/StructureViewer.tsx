import { useEffect, useRef, useState } from "react";
import {
  api,
  type PoseExportQuery,
  type PoseInteractionsResponse,
  type PosePdbResponse,
} from "../api";
import { finishDownload, type DownloadOutcome } from "../download";
import { INTERACTION_STYLE } from "../interactionStyle";
import { InteractionDiagram } from "./InteractionDiagram";
import {
  POSE_INVALID_EXPLANATION,
  POSE_INVALID_MARKER,
  poseFailureLabels,
  type PoseValidityState,
} from "../poseValidity";

/* Minimal surface of 3Dmol.js we use. The library is bundled (npm "3dmol",
   BSD-3-Clause) and loaded on demand from this app's own assets, so the viewer
   works offline. */
type Vec = { x: number; y: number; z: number };
type Viewer3D = {
  clear: () => void;
  addModel: (data: string, format: string) => unknown;
  setStyle: (sel: object, style: object) => void;
  addStyle: (sel: object, style: object) => void;
  addBox: (spec: object) => unknown;
  addCylinder: (spec: object) => unknown;
  addResLabels: (sel: object, style?: object) => void;
  removeAllShapes: () => void;
  removeAllLabels: () => void;
  zoomTo: (sel?: object, durationMs?: number) => void;
  render: () => void;
  resize: () => void;
};
type Mol3D = { createViewer: (el: HTMLElement, config: Record<string, unknown>) => Viewer3D };

let molPromise: Promise<Mol3D> | null = null;
function load3Dmol(): Promise<Mol3D> {
  if (!molPromise) {
    molPromise = import("3dmol")
      .then((mod) => {
        const m = mod as unknown as Mol3D & { default?: Mol3D };
        const lib = typeof m.createViewer === "function" ? m : m.default;
        if (!lib || typeof lib.createViewer !== "function") {
          throw new Error("3D viewer library did not load");
        }
        return lib;
      })
      .catch((e) => {
        molPromise = null;
        throw e;
      });
  }
  return molPromise;
}

type PoseMeta = { stem: string; ligand: string; model_count: number; run_id?: string | null };

const SCORE_LABEL: Record<string, string> = {
  vina_kcal_mol: "Vina score (kcal/mol)",
  minimized_affinity_kcal_mol: "Minimized affinity (kcal/mol)",
  cnn_score: "CNN score",
  cnn_affinity: "CNN affinity",
};

const CONTEXT_LABEL: Record<string, string> = {
  binding_site_source: "Binding site from",
  binding_site: "Binding site",
  binding_site_method: "Binding-site method",
  grid_source: "Grid from",
  prep_steps: "Preparation steps",
  prep_steps_applied: "Preparation steps",
  preparation_steps: "Preparation steps",
  prep_warnings: "Preparation warnings",
  preparation_warnings: "Preparation warnings",
  validation_warnings: "Validation warnings",
  warnings: "Run warnings",
};

function contextText(value: unknown): string {
  if (value == null) return "";
  if (Array.isArray(value)) return value.map(contextText).filter(Boolean).join("; ");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k.replace(/_/g, " ")}: ${contextText(v)}`)
      .join("; ");
  }
  return String(value);
}

function v(p: number[]): Vec {
  return { x: p[0], y: p[1], z: p[2] };
}

export function StructureViewer({
  stationId,
  targets,
  preferredLigand = "",
  showDiagram = true,
  validityByLigand,
}: {
  stationId: string;
  targets: Array<{
    target: string;
    pose_count: number;
    poses: PoseMeta[];
  }>;
  preferredLigand?: string;
  showDiagram?: boolean;
  /**
   * Ligand name -> pose-validity state, from the results rows. The pose files
   * the viewer loads carry no verdict of their own, so the caller supplies it.
   * Absent, or missing an entry, means "no verdict": the viewer then says
   * nothing rather than implying the pose is fine.
   */
  validityByLigand?: Record<string, PoseValidityState | null>;
}) {
  const [target, setTarget] = useState("");
  const [stem, setStem] = useState("");
  const [model, setModel] = useState(0);
  const [showReceptor, setShowReceptor] = useState(true);
  const [showPocket, setShowPocket] = useState(true);
  const [showLabels, setShowLabels] = useState(false);
  const [showBox, setShowBox] = useState(false);
  const [showContacts, setShowContacts] = useState(true);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pose, setPose] = useState<PosePdbResponse | null>(null);
  const [contacts, setContacts] = useState<PoseInteractionsResponse | null>(null);
  const [contactsBusy, setContactsBusy] = useState(false);
  const [contactsError, setContactsError] = useState<string | null>(null);
  const [exportBusy, setExportBusy] = useState(false);
  /** Bumped after each full scene draw so the shape layer is redrawn on top. */
  const [sceneVersion, setSceneVersion] = useState(0);
  const [exportMsg, setExportMsg] = useState<DownloadOutcome | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<Viewer3D | null>(null);
  const ligandModelRef = useRef<unknown>(null);
  const receptorModelRef = useRef<unknown>(null);

  const current = targets.find((t) => t.target === target);
  const poses = (current?.poses || []).filter((p) =>
    filter.trim() ? p.stem.toLowerCase().includes(filter.trim().toLowerCase()) : true,
  );
  const selectedMeta = poses.find((p) => p.stem === stem);
  const poseRunId = current?.poses.find((p) => p.stem === stem)?.run_id || null;
  const modelCount = selectedMeta?.model_count || 1;

  useEffect(() => {
    if (!targets.length) {
      setTarget("");
      setStem("");
      return;
    }
    const needle = preferredLigand.trim().toLowerCase();
    const preferredTarget = needle
      ? targets.find((item) =>
          item.poses.some(
            (p) => p.ligand.toLowerCase() === needle || p.stem.toLowerCase().includes(needle),
          ),
        )
      : undefined;
    setTarget((prev) =>
      preferredTarget
        ? preferredTarget.target
        : prev && targets.some((item) => item.target === prev)
          ? prev
          : targets[0].target,
    );
  }, [targets, preferredLigand]);

  useEffect(() => {
    if (!poses.length) {
      setStem("");
      return;
    }
    const needle = preferredLigand.trim().toLowerCase();
    const preferredPose = needle
      ? poses.find((p) => p.ligand.toLowerCase() === needle || p.stem.toLowerCase().includes(needle))
      : undefined;
    const nextStem =
      preferredPose?.stem || (stem && poses.some((p) => p.stem === stem) ? stem : poses[0].stem);
    setStem(nextStem);
    const selected = poses.find((p) => p.stem === nextStem) || poses[0];
    setModel((m) => Math.min(m, Math.max(0, (selected?.model_count || 1) - 1)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target, filter, current, preferredLigand]);

  // Fetch the pose (and receptor) whenever the selection changes.
  useEffect(() => {
    if (!stationId || !target || !stem) {
      setPose(null);
      return;
    }
    let cancelled = false;
    setBusy(true);
    setError(null);
    setExportMsg(null);
    setExportError(null);
    api
      .posePdb(stationId, target, stem, { model, include_receptor: true, run_id: poseRunId })
      .then((data) => {
        if (!cancelled) setPose(data);
      })
      .catch((e) => {
        if (!cancelled) {
          setPose(null);
          setError(e instanceof Error ? e.message : String(e));
        }
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, target, stem, model, poseRunId]);

  // Contacts are slower (PLIP); they arrive after the 3D view is up.
  useEffect(() => {
    if (!stationId || !target || !stem) {
      setContacts(null);
      return;
    }
    let cancelled = false;
    setContacts(null);
    setContactsBusy(true);
    setContactsError(null);
    api
      .poseInteractions(stationId, target, stem, { model, run_id: poseRunId })
      .then((data) => {
        if (!cancelled) setContacts(data);
      })
      .catch((e) => {
        if (!cancelled) setContactsError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setContactsBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, target, stem, model, poseRunId]);

  // Draw the scene. Opens focused on the binding site (pose + pocket residues).
  useEffect(() => {
    if (!pose) return;
    let cancelled = false;
    (async () => {
      try {
        const lib = await load3Dmol();
        if (cancelled || !hostRef.current) return;
        if (!viewerRef.current) {
          viewerRef.current = lib.createViewer(hostRef.current, { backgroundColor: "white" });
        }
        const viewer = viewerRef.current;
        viewer.clear();
        viewer.removeAllLabels();
        receptorModelRef.current = null;
        if (pose.receptor_pdb) {
          const rec = viewer.addModel(pose.receptor_pdb, "pdb");
          receptorModelRef.current = rec;
          viewer.setStyle(
            { model: rec },
            showReceptor ? { cartoon: { color: "lightgray", opacity: 0.8 } } : {},
          );
          if (showPocket && pose.pocket_residues?.length) {
            const byChain = new Map<string, number[]>();
            for (const r of pose.pocket_residues) {
              byChain.set(r.chain, [...(byChain.get(r.chain) || []), r.resnr]);
            }
            for (const [chain, resi] of byChain) {
              const sel = chain ? { model: rec, chain, resi } : { model: rec, resi };
              viewer.addStyle(
                { ...sel, not: { elem: "H" } },
                { stick: { colorscheme: "grayCarbon", radius: 0.14 } },
              );
              if (showLabels) {
                viewer.addResLabels(
                  { ...sel, atom: "CA" },
                  { fontSize: 11, fontColor: "#0a2540", backgroundOpacity: 0.65, backgroundColor: "white" },
                );
              }
            }
          }
        }
        const lig = viewer.addModel(pose.ligand_pdb, "pdb");
        ligandModelRef.current = lig;
        viewer.setStyle({ model: lig }, { stick: { colorscheme: "greenCarbon", radius: 0.22 } });
        // Binding-site focus: the pose plus everything within 5 Å of it.
        viewer.zoomTo({ within: { distance: 5, sel: { model: lig } } });
        viewer.render();
        setSceneVersion((n) => n + 1);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [pose, showReceptor, showPocket, showLabels, showBox]);

  // Contact lines on top of the scene; redrawn without moving the camera.
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || !pose) return;
    viewer.removeAllShapes();
    if (showBox && pose.box_center && pose.box_size) {
      viewer.addBox({
        center: v(pose.box_center),
        dimensions: { w: pose.box_size[0], h: pose.box_size[1], d: pose.box_size[2] },
        color: "teal",
        opacity: 0.12,
      });
    }
    if (showContacts && contacts && contacts.model === pose.model && contacts.stem === pose.stem) {
      for (const it of contacts.interactions) {
        if (it.ligand_point.length !== 3 || it.protein_point.length !== 3) continue;
        viewer.addCylinder({
          start: v(it.ligand_point),
          end: v(it.protein_point),
          radius: 0.06,
          color: INTERACTION_STYLE[it.type]?.color || "black",
          dashed: true,
          fromCap: 1,
          toCap: 1,
        });
      }
    }
    viewer.render();
  }, [contacts, pose, showContacts, showBox, sceneVersion]);

  useEffect(() => {
    const onResize = () => viewerRef.current?.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  function focusSite() {
    const viewer = viewerRef.current;
    if (!viewer || !ligandModelRef.current) return;
    viewer.zoomTo({ within: { distance: 5, sel: { model: ligandModelRef.current } } }, 400);
  }

  function wholeProtein() {
    const viewer = viewerRef.current;
    if (!viewer) return;
    viewer.zoomTo(receptorModelRef.current ? { model: receptorModelRef.current } : {}, 400);
  }

  async function poseExport(kind: "sdf" | "sdf-all" | "pml") {
    if (!stationId || !target || !stem) return;
    setExportBusy(true);
    setExportMsg(null);
    setExportError(null);
    const sel: PoseExportQuery = {
      target,
      stem,
      run_id: poseRunId,
      models: kind === "sdf-all" ? Array.from({ length: modelCount }, (_, i) => i) : [model],
    };
    try {
      const res =
        kind === "pml"
          ? await api.downloadPymolScript(stationId, sel)
          : await api.downloadPosesSdf(stationId, sel);
      setExportMsg(finishDownload(res, "this pose could not be exported."));
    } catch (e) {
      setExportError(e instanceof Error ? e.message : String(e));
    } finally {
      setExportBusy(false);
    }
  }

  if (!targets.length) {
    return <p className="muted">Docked poses will appear here after a successful run.</p>;
  }

  const scores = Object.entries(pose?.scores || {});
  const runContext = Object.entries(pose?.run_context || {}).filter(([, val]) => contextText(val));

  // The pose on screen, and whether it is physically possible. The banner is
  // deliberately above the canvas and not a corner badge: this viewer is where
  // a pose gets screenshotted, and a mark that can be cropped out is no mark.
  const selectedLigand = poses.find((p) => p.stem === stem)?.ligand ?? "";
  const selectedValidity = validityByLigand?.[selectedLigand] ?? null;

  return (
    <div>
      {selectedValidity && !selectedValidity.valid && (
        <div
          className="error"
          role="alert"
          style={{ marginBottom: "0.75rem", fontWeight: 600 }}
        >
          {POSE_INVALID_MARKER}
          <div style={{ fontWeight: 400, marginTop: "0.25rem" }}>
            Failed: {poseFailureLabels(selectedValidity.failures).join("; ")}.
          </div>
          <div className="muted" style={{ fontWeight: 400, marginTop: "0.25rem" }}>
            {POSE_INVALID_EXPLANATION}
          </div>
        </div>
      )}
      <div className="row" style={{ marginBottom: "0.75rem", flexWrap: "wrap" }}>
        <label>
          Target
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            {targets.map((t) => (
              <option key={t.target} value={t.target}>
                {t.target} ({t.pose_count})
              </option>
            ))}
          </select>
        </label>
        <label>
          Filter
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="ligand…" />
        </label>
        <label>
          Ligand
          <select
            value={stem}
            onChange={(e) => {
              setStem(e.target.value);
              setModel(0);
            }}
            disabled={!poses.length}
          >
            {poses.map((p) => (
              <option key={p.stem} value={p.stem}>
                {p.ligand}
              </option>
            ))}
          </select>
        </label>
        <label>
          Pose
          <span className="row" style={{ gap: "0.25rem", flexWrap: "nowrap" }}>
            <button
              type="button"
              className="secondary"
              aria-label="Previous pose"
              disabled={model <= 0}
              onClick={() => setModel((m) => Math.max(0, m - 1))}
            >
              ‹
            </button>
            <select value={model} onChange={(e) => setModel(Number(e.target.value))} aria-label="Pose rank">
              {Array.from({ length: modelCount }, (_, i) => (
                <option key={i} value={i}>
                  {i + 1} / {modelCount}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="secondary"
              aria-label="Next pose"
              disabled={model >= modelCount - 1}
              onClick={() => setModel((m) => Math.min(modelCount - 1, m + 1))}
            >
              ›
            </button>
          </span>
        </label>
      </div>
      <div className="row viewer-toggles" style={{ marginBottom: "0.5rem", flexWrap: "wrap" }}>
        <label className="check-row">
          <input type="checkbox" checked={showReceptor} onChange={(e) => setShowReceptor(e.target.checked)} />
          Protein cartoon
        </label>
        <label className="check-row">
          <input type="checkbox" checked={showPocket} onChange={(e) => setShowPocket(e.target.checked)} />
          Pocket residues
        </label>
        <label className="check-row">
          <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
          Residue labels
        </label>
        <label className="check-row">
          <input type="checkbox" checked={showContacts} onChange={(e) => setShowContacts(e.target.checked)} />
          Contacts
        </label>
        <label className="check-row">
          <input type="checkbox" checked={showBox} onChange={(e) => setShowBox(e.target.checked)} />
          Docking box
        </label>
        <button type="button" className="secondary" onClick={focusSite} disabled={!pose}>
          Focus binding site
        </button>
        <button type="button" className="secondary" onClick={wholeProtein} disabled={!pose}>
          Whole protein
        </button>
      </div>
      {error && <div className="error">{error}</div>}
      {pose && !pose.receptor_pdb && (
        <div className="warn-banner">
          No receptor structure was found for {pose.target}; only the ligand pose is shown.
        </div>
      )}
      <div style={{ position: "relative" }}>
        <div
          ref={hostRef}
          className="structure-viewer"
          style={{ width: "100%", height: 480, position: "relative", borderRadius: 10 }}
        />
        {busy && (
          <div className="viewer-busy muted" aria-live="polite">
            Loading structure…
          </div>
        )}
      </div>
      {pose && (
        <div className="pose-facts">
          {scores.map(([k, val]) => (
            <span key={k}>
              <strong>{SCORE_LABEL[k] || k}:</strong> {val}
            </span>
          ))}
          {!!pose.pocket_residues?.length && (
            <span>
              <strong>Pocket ({pose.pocket_cutoff_a ?? 5} Å):</strong>{" "}
              {pose.pocket_residues.map((r) => r.label).join(", ")}
            </span>
          )}
          {runContext.map(([k, val]) => (
            <span key={k}>
              <strong>{CONTEXT_LABEL[k] || k.replace(/_/g, " ")}:</strong> {contextText(val)}
            </span>
          ))}
        </div>
      )}
      <div className="row" style={{ marginTop: "0.75rem", flexWrap: "wrap" }}>
        <button type="button" className="secondary" disabled={exportBusy || !pose} onClick={() => void poseExport("sdf")}>
          This pose (SDF)
        </button>
        {modelCount > 1 && (
          <button type="button" className="secondary" disabled={exportBusy || !pose} onClick={() => void poseExport("sdf-all")}>
            All {modelCount} poses of this ligand (SDF)
          </button>
        )}
        <button type="button" className="secondary" disabled={exportBusy || !pose} onClick={() => void poseExport("pml")}>
          Open in PyMOL (.pml)
        </button>
      </div>
      {exportError && <div className="error">{exportError}</div>}
      {exportMsg && (
        <div className={exportMsg.kind === "success" ? "success" : "warn-banner"}>{exportMsg.text}</div>
      )}
      {showDiagram && (
        <div style={{ marginTop: "1rem" }}>
          <h4 style={{ margin: "0 0 0.4rem" }}>
            Interaction diagram{contacts ? ` — ${contacts.ligand}, pose ${contacts.model + 1}` : ""}
          </h4>
          <InteractionDiagram data={contacts} busy={contactsBusy} error={contactsError} />
        </div>
      )}
    </div>
  );
}
