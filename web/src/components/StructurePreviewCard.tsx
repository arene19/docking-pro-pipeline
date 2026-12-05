import { useEffect, useState } from "react";
import { api, type StructurePreview } from "../api";
import { useAppState } from "../state";

const previewCache = new Map<string, StructurePreview>();
const previewInflight = new Map<string, Promise<StructurePreview>>();

function previewKey(stationId: string, name: string, smiles?: string): string {
  return `${stationId}\0${name}\0${(smiles || "").trim()}`;
}

/** RDKit 2D SVG as a data URL. This is the built molecule, not a static PNG. */
export function svgPreviewSrc(svg?: string | null): string {
  const clean = String(svg || "")
    .replace(/<\?xml[^>]*>/i, "")
    .replace(/<!DOCTYPE[^>]*>/i, "");
  if (!clean.includes("<svg")) return "";
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(clean)}`;
}

function pictureAlt(preview: StructurePreview): string {
  return [preview.name || "Ligand", preview.formula ? `formula ${preview.formula}` : ""]
    .filter(Boolean)
    .join(", ");
}

export function MolDrawing({
  preview,
  className = "arene-mol-img",
}: {
  preview: StructurePreview;
  className?: string;
}) {
  const clean = String(preview.svg || "")
    .replace(/<\?xml[^>]*>/i, "")
    .replace(/<!DOCTYPE[^>]*>/i, "");
  if (!clean.includes("<svg")) {
    const src = svgPreviewSrc(preview.svg);
    if (!src) {
      return (
        <p className="arene-preview-error" role="alert">
          {preview.message || "Could not draw this SMILES."}
        </p>
      );
    }
    return <img className={className} src={src} alt={pictureAlt(preview)} />;
  }
  return (
    <div
      className={className}
      role="img"
      aria-label={pictureAlt(preview)}
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  );
}

function loadLigandDrawing(stationId: string, name: string, smiles?: string): Promise<StructurePreview> {
  const key = previewKey(stationId, name, smiles);
  const cached = previewCache.get(key);
  if (cached) return Promise.resolve(cached);
  const pending = previewInflight.get(key);
  if (pending) return pending;
  const req = (
    smiles?.trim()
      ? api.structurePreview(stationId, { smiles, name })
      : api.savedLigandPreview(stationId, name)
  )
    .then((drawn) => {
      previewCache.set(key, drawn);
      previewInflight.delete(key);
      return drawn;
    })
    .catch((err) => {
      previewInflight.delete(key);
      throw err;
    });
  previewInflight.set(key, req);
  return req;
}

/** Live RDKit drawing for one library row. */
export function LigandThumb({
  stationId,
  name,
  smiles,
}: {
  stationId: string;
  name: string;
  smiles?: string;
}) {
  const { bootstrapped, needsLogin } = useAppState();
  const ready = bootstrapped && !needsLogin;
  const [preview, setPreview] = useState<StructurePreview | null>(() => {
    return previewCache.get(previewKey(stationId, name, smiles)) || null;
  });
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!ready || !stationId || !name) {
      return;
    }
    const cached = previewCache.get(previewKey(stationId, name, smiles));
    if (cached) {
      setPreview(cached);
      setError(null);
      return;
    }
    setError(null);
    loadLigandDrawing(stationId, name, smiles)
      .then((drawn) => {
        if (!cancelled) {
          setPreview(drawn);
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, name, smiles, ready]);

  if (error) {
    const sentence = error.trim() || "Could not draw this SMILES.";
    return (
      <div className="arene-structure-fallback">
        {preview && svgPreviewSrc(preview.svg) ? (
          <div className="arene-ligand-thumb">
            <MolDrawing preview={preview} className="arene-mol-img arene-mol-img-thumb" />
          </div>
        ) : null}
        <p className="arene-structure-note" role="alert">
          {sentence}
        </p>
      </div>
    );
  }
  if (!preview) {
    return <span className="arene-thumb-miss muted">…</span>;
  }
  if (!svgPreviewSrc(preview.svg)) {
    const sentence = (preview.message || "").trim();
    if (sentence && sentence !== "Valid SMILES") {
      return (
        <p className="arene-structure-note" role="alert">
          {sentence}
        </p>
      );
    }
    return <span className="arene-thumb-miss" title={preview.message || "No drawing"}>—</span>;
  }
  return (
    <div className="arene-ligand-thumb">
      <MolDrawing preview={preview} className="arene-mol-img arene-mol-img-thumb" />
    </div>
  );
}

export function StructurePreviewCard({
  previews,
  loading = false,
  error = null,
  empty = "Paste a SMILES, then click Preview.",
  compact = false,
  id,
}: {
  previews: StructurePreview[];
  loading?: boolean;
  error?: string | null;
  empty?: string;
  compact?: boolean;
  id?: string;
}) {
  const shown = previews.filter((p) => p && (p.svg || p.message));

  return (
    <div className={`arene-ligand-preview${compact ? " arene-ligand-preview-compact" : ""}`} id={id} aria-live="polite">
      <div className="arene-preview-stage">
        {loading ? (
          <p className="arene-preview-loading" role="status">
            Drawing the molecule…
          </p>
        ) : error ? (
          <p className="arene-preview-error" role="alert">
            {error}
          </p>
        ) : shown.length === 0 ? (
          <p className="arene-preview-empty">{empty}</p>
        ) : (
          <div className="arene-ligand-preview-row">
            {shown.map((preview) => (
              <figure key={preview.name || preview.canonical_smiles || preview.smiles || preview.svg} className="arene-mol-figure">
                <MolDrawing preview={preview} />
                {preview.formula ? <figcaption>{preview.formula}</figcaption> : null}
              </figure>
            ))}
          </div>
        )}
      </div>
      {shown.flatMap((preview) =>
        (preview.warnings || []).map((w) => (
          <p key={`${preview.name || preview.smiles}-${w}`} className="arene-preview-warn">
            {w}
          </p>
        )),
      )}
    </div>
  );
}
