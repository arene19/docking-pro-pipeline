import { useEffect, useRef, useState } from "react";
import { api, type PosePdbResponse } from "../api";

declare global {
  interface Window {
    $3Dmol?: {
      createViewer: (
        element: HTMLElement,
        config: Record<string, unknown>,
      ) => {
        clear: () => void;
        addModel: (data: string, format: string) => unknown;
        setStyle: (sel: object, style: object) => void;
        addStyle: (sel: object, style: object) => void;
        addBox: (spec: object) => void;
        zoomTo: () => void;
        render: () => void;
      };
    };
  }
}

let scriptPromise: Promise<void> | null = null;

function load3Dmol(): Promise<void> {
  if (window.$3Dmol) return Promise.resolve();
  if (scriptPromise) return scriptPromise;
  scriptPromise = new Promise((resolve, reject) => {
    const existing = document.querySelector('script[data-3dmol="1"]');
    if (existing) {
      existing.addEventListener("load", () => resolve());
      existing.addEventListener("error", () => reject(new Error("3Dmol failed to load")));
      return;
    }
    const script = document.createElement("script");
    script.src = "https://cdnjs.cloudflare.com/ajax/libs/3Dmol/2.4.2/3Dmol-min.js";
    script.async = true;
    script.dataset["3dmol"] = "1";
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("3Dmol failed to load"));
    document.head.appendChild(script);
  });
  return scriptPromise;
}

type PoseMeta = { stem: string; ligand: string; model_count: number; run_id?: string | null };

export function StructureViewer({
  stationId,
  targets,
  preferredLigand = "",
}: {
  stationId: string;
  targets: Array<{
    target: string;
    pose_count: number;
    poses: PoseMeta[];
  }>;
  preferredLigand?: string;
}) {
  const [target, setTarget] = useState("");
  const [stem, setStem] = useState("");
  const [model, setModel] = useState(0);
  const [showReceptor, setShowReceptor] = useState(true);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<ReturnType<NonNullable<typeof window.$3Dmol>["createViewer"]> | null>(
    null,
  );

  const current = targets.find((t) => t.target === target);
  const poses = (current?.poses || []).filter((p) =>
    filter.trim() ? p.stem.toLowerCase().includes(filter.trim().toLowerCase()) : true,
  );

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
            (pose) =>
              pose.ligand.toLowerCase() === needle ||
              pose.stem.toLowerCase().includes(needle),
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
      ? poses.find(
          (pose) =>
            pose.ligand.toLowerCase() === needle ||
            pose.stem.toLowerCase().includes(needle),
        )
      : undefined;
    const nextStem =
      preferredPose?.stem ||
      (stem && poses.some((pose) => pose.stem === stem) ? stem : poses[0].stem);
    setStem(nextStem);
    const selected = poses.find((pose) => pose.stem === nextStem) || poses[0];
    setModel((m) => Math.min(m, Math.max(0, (selected?.model_count || 1) - 1)));
  }, [target, filter, current, preferredLigand]);

  useEffect(() => {
    if (!stationId || !target || !stem) return;
    let cancelled = false;
    async function renderPose() {
      setBusy(true);
      setError(null);
      try {
        await load3Dmol();
        if (cancelled || !hostRef.current || !window.$3Dmol) return;
        const poseRunId = current?.poses.find((pose) => pose.stem === stem)?.run_id || null;
        const data: PosePdbResponse = await api.posePdb(stationId, target, stem, {
          model,
          include_receptor: showReceptor,
          run_id: poseRunId,
        });
        if (cancelled || !hostRef.current) return;
        if (!viewerRef.current) {
          viewerRef.current = window.$3Dmol.createViewer(hostRef.current, {
            backgroundColor: "white",
          });
        }
        const viewer = viewerRef.current;
        viewer.clear();
        if (data.receptor_pdb) {
          viewer.addModel(data.receptor_pdb, "pdb");
          viewer.setStyle({}, { cartoon: { color: "lightgray", opacity: 0.85 } });
        }
        viewer.addModel(data.ligand_pdb, "pdb");
        viewer.addStyle({ model: -1 }, { stick: { colorscheme: "default", radius: 0.2 } });
        if (data.box_center && data.box_size) {
          const [cx, cy, cz] = data.box_center;
          const [sx, sy, sz] = data.box_size;
          viewer.addBox({
            center: { x: cx, y: cy, z: cz },
            dimensions: { w: sx, h: sy, d: sz },
            color: "teal",
            opacity: 0.15,
          });
        }
        viewer.zoomTo();
        viewer.render();
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setBusy(false);
      }
    }
    void renderPose();
    return () => {
      cancelled = true;
    };
  }, [stationId, target, stem, model, showReceptor, current]);

  if (!targets.length) {
    return <p className="muted">Docked poses will appear here after a successful run.</p>;
  }

  const selectedMeta = poses.find((p) => p.stem === stem);
  const modelCount = selectedMeta?.model_count || 1;

  return (
    <div>
      <div className="row" style={{ marginBottom: "0.75rem" }}>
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
          Pose
          <select value={stem} onChange={(e) => setStem(e.target.value)} disabled={!poses.length}>
            {poses.map((p) => (
              <option key={p.stem} value={p.stem}>
                {p.stem}
              </option>
            ))}
          </select>
        </label>
        {modelCount > 1 && (
          <label>
            Rank
            <select value={model} onChange={(e) => setModel(Number(e.target.value))}>
              {Array.from({ length: modelCount }, (_, i) => (
                <option key={i} value={i}>
                  Pose {i + 1} / {modelCount}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="check-row" style={{ marginTop: "1.4rem" }}>
          <input
            type="checkbox"
            checked={showReceptor}
            onChange={(e) => setShowReceptor(e.target.checked)}
          />
          Show receptor
        </label>
      </div>
      {error && <div className="error">{error}</div>}
      {busy && <p className="muted">Loading structure…</p>}
      <div
        ref={hostRef}
        className="structure-viewer"
        style={{ width: "100%", height: 480, position: "relative", borderRadius: 10 }}
      />
    </div>
  );
}
