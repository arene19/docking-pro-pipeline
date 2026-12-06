/** 2D protein–ligand interaction diagram for one pose (SVG, no external libraries). */

import { useMemo, useRef, useState } from "react";
import type { PoseInteraction, PoseInteractionType, PoseInteractionsResponse } from "../api";
import { triggerDownload } from "../download";
import {
  BOND_SOURCE_NOTE,
  CORE_INTERACTION_TYPES,
  ENGINE_LABEL,
  INTERACTION_STYLE,
} from "../interactionStyle";

const SCALE = 42; // px per RDKit 2D unit (~1 bond length)
const NODE_W = 92;
const NODE_H = 34;

const ELEMENT_COLOR: Record<string, string> = {
  N: "#1d4ed8",
  O: "#dc2626",
  S: "#a16207",
  P: "#c2410c",
  F: "#15803d",
  Cl: "#15803d",
  Br: "#9a3412",
  I: "#7e22ce",
};

type Pt = { x: number; y: number };

type ResidueNode = {
  key: string;
  label: string;
  chain: string;
  items: PoseInteraction[];
  anchor: Pt;
  angle: number;
  pos: Pt;
};

function mean(points: Pt[]): Pt {
  if (!points.length) return { x: 0, y: 0 };
  return {
    x: points.reduce((s, p) => s + p.x, 0) / points.length,
    y: points.reduce((s, p) => s + p.y, 0) / points.length,
  };
}

/** Small aromatic rings (5/6) from the 2D bond graph, for the inner ring circle. */
function aromaticRings(bonds: Array<{ a: number; b: number; order: number }>): number[][] {
  const adj = new Map<number, number[]>();
  for (const b of bonds) {
    if (b.order !== 1.5) continue;
    adj.set(b.a, [...(adj.get(b.a) || []), b.b]);
    adj.set(b.b, [...(adj.get(b.b) || []), b.a]);
  }
  const rings = new Map<string, number[]>();
  for (const b of bonds) {
    if (b.order !== 1.5) continue;
    // Shortest path b.a -> b.b not using the edge itself.
    const prev = new Map<number, number>([[b.a, -1]]);
    const queue = [b.a];
    while (queue.length) {
      const cur = queue.shift()!;
      if (cur === b.b) break;
      for (const n of adj.get(cur) || []) {
        if (cur === b.a && n === b.b) continue;
        if (!prev.has(n)) {
          prev.set(n, cur);
          queue.push(n);
        }
      }
    }
    if (!prev.has(b.b)) continue;
    const path: number[] = [];
    for (let c = b.b; c !== -1; c = prev.get(c)!) path.push(c);
    if (path.length === 5 || path.length === 6) {
      rings.set([...path].sort((x, y) => x - y).join(","), path);
    }
  }
  return [...rings.values()];
}

/** Spread residue nodes around the ligand near the atoms they touch, without overlap. */
function placeNodes(nodes: ResidueNode[], center: Pt, radius: number): number {
  if (!nodes.length) return radius;
  let r = radius;
  const minGap = () => (NODE_W * 0.82) / r;
  while (nodes.length * minGap() > 2 * Math.PI * 0.95) r += 20;
  const sorted = [...nodes].sort((a, b) => a.angle - b.angle);
  const want = sorted.map((n) => n.angle);
  const got = [...want];
  for (let pass = 0; pass < 60; pass += 1) {
    let moved = false;
    for (let i = 0; i < got.length; i += 1) {
      const j = (i + 1) % got.length;
      let gap = got[j] - got[i];
      if (j === 0) gap += 2 * Math.PI;
      if (got.length > 1 && gap < minGap()) {
        const push = (minGap() - gap) / 2 + 1e-3;
        got[i] -= push;
        got[j] += push;
        moved = true;
      }
    }
    // Gentle pull back toward the preferred angle.
    for (let i = 0; i < got.length; i += 1) got[i] += (want[i] - got[i]) * 0.05;
    if (!moved) break;
  }
  sorted.forEach((n, i) => {
    n.angle = got[i];
    n.pos = { x: center.x + Math.cos(got[i]) * r, y: center.y + Math.sin(got[i]) * r };
  });
  return r;
}

export function InteractionDiagram({
  data,
  busy,
  error,
}: {
  data: PoseInteractionsResponse | null;
  busy: boolean;
  error: string | null;
}) {
  const [hidden, setHidden] = useState<Set<PoseInteractionType>>(new Set());
  const [msg, setMsg] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const layout = useMemo(() => {
    if (!data || !data.ligand_2d.atoms.length) return null;
    const atoms = new Map<number, Pt & { element: string; charge: number; hs: number }>();
    for (const a of data.ligand_2d.atoms) {
      atoms.set(a.id, { x: a.x * SCALE, y: a.y * SCALE, element: a.element, charge: a.charge, hs: a.hs });
    }
    const pts = [...atoms.values()];
    const center = mean(pts);
    const ligRadius = Math.max(40, ...pts.map((p) => Math.hypot(p.x - center.x, p.y - center.y)));
    const groups = new Map<string, ResidueNode>();
    data.interactions.forEach((it) => {
      const anchorPts = it.ligand_atoms.map((id) => atoms.get(id)).filter(Boolean) as Pt[];
      const anchor = anchorPts.length ? mean(anchorPts) : center;
      const key = it.residue;
      const node = groups.get(key) || {
        key,
        label: `${it.resname}${it.resnr}`,
        chain: it.chain,
        items: [],
        anchor,
        angle: 0,
        pos: { x: 0, y: 0 },
      };
      node.items.push(it);
      groups.set(key, node);
    });
    const nodes = [...groups.values()];
    nodes.forEach((n, i) => {
      const anchors = n.items.flatMap((it) => it.ligand_atoms.map((id) => atoms.get(id)).filter(Boolean) as Pt[]);
      n.anchor = anchors.length ? mean(anchors) : center;
      const dx = n.anchor.x - center.x;
      const dy = n.anchor.y - center.y;
      n.angle = Math.hypot(dx, dy) < 1 ? (2 * Math.PI * i) / Math.max(1, nodes.length) : Math.atan2(dy, dx);
    });
    const r = placeNodes(nodes, center, ligRadius + 70);
    const pad = NODE_W / 2 + 16;
    const minX = Math.min(center.x - r, ...pts.map((p) => p.x)) - pad;
    const maxX = Math.max(center.x + r, ...pts.map((p) => p.x)) + pad;
    const minY = Math.min(center.y - r, ...pts.map((p) => p.y)) - NODE_H;
    const maxY = Math.max(center.y + r, ...pts.map((p) => p.y)) + NODE_H;
    return {
      atoms,
      nodes,
      rings: aromaticRings(data.ligand_2d.bonds),
      viewBox: `${minX} ${minY} ${maxX - minX} ${maxY - minY}`,
      width: maxX - minX,
    };
  }, [data]);

  if (error) return <div className="error">Interaction diagram unavailable: {error}</div>;
  if (busy && !data) return <p className="muted">Computing interactions for this pose…</p>;
  if (!data || !layout) return null;

  const counts = new Map<PoseInteractionType, number>();
  data.interactions.forEach((it) => counts.set(it.type, (counts.get(it.type) || 0) + 1));
  const legendTypes = [
    ...CORE_INTERACTION_TYPES,
    ...(counts.get("halogen") ? (["halogen"] as PoseInteractionType[]) : []),
  ];
  const toggle = (t: PoseInteractionType) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(t)) next.delete(t);
      else next.add(t);
      return next;
    });

  function downloadSvg() {
    if (!svgRef.current || !data) return;
    const clone = svgRef.current.cloneNode(true) as SVGSVGElement;
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    const text = new XMLSerializer().serializeToString(clone);
    const name = `${data.ligand}_${data.target}_pose${data.model + 1}_interactions.svg`;
    setMsg(triggerDownload(new Blob([text], { type: "image/svg+xml" }), name));
  }

  const bondNote = BOND_SOURCE_NOTE[data.bond_source];
  const { atoms, nodes, rings } = layout;

  return (
    <div>
      <p className="muted" style={{ marginTop: 0 }}>
        {ENGINE_LABEL[data.engine] || ""} {bondNote || ""}
      </p>
      {data.warnings.map((w) => (
        <div key={w} className="warn-banner">
          {w}
        </div>
      ))}
      {msg && <div className="success">{msg}</div>}
      <div className="interaction-legend" role="group" aria-label="Interaction types">
        {legendTypes.map((t) => {
          const style = INTERACTION_STYLE[t];
          const n = counts.get(t) || 0;
          return (
            <button
              key={t}
              type="button"
              className={`legend-item${hidden.has(t) ? " off" : ""}`}
              onClick={() => toggle(t)}
              title={`${style.help} Click to ${hidden.has(t) ? "show" : "hide"}.`}
              aria-pressed={!hidden.has(t)}
            >
              <svg width="34" height="10" aria-hidden="true">
                <line x1="1" y1="5" x2="33" y2="5" stroke={style.color} strokeWidth="2.5" strokeDasharray={style.dash} />
              </svg>
              {style.label} ({n})
            </button>
          );
        })}
        <button type="button" className="secondary" onClick={downloadSvg} style={{ marginLeft: "auto" }}>
          Download SVG
        </button>
      </div>
      {data.interactions.length === 0 && (
        <p className="muted">No contacts were found for this pose within the distance limits.</p>
      )}
      <div className="interaction-diagram">
        <svg
          ref={svgRef}
          viewBox={layout.viewBox}
          width="100%"
          style={{ maxHeight: 560, minHeight: 320 }}
          role="img"
          aria-label={`2D interaction diagram for ${data.ligand} pose ${data.model + 1}`}
          fontFamily="Segoe UI, system-ui, sans-serif"
        >
          {/* interaction lines (under everything else) */}
          {nodes.flatMap((n) =>
            n.items
              .filter((it) => !hidden.has(it.type))
              .map((it, k) => {
                const style = INTERACTION_STYLE[it.type];
                const from = mean(it.ligand_atoms.map((id) => atoms.get(id)).filter(Boolean) as Pt[]);
                const start = it.ligand_atoms.length ? from : n.anchor;
                const offset = (k - (n.items.length - 1) / 2) * 6;
                const end = { x: n.pos.x + offset, y: n.pos.y };
                return (
                  <g key={`${n.key}-${k}`}>
                    <line
                      x1={start.x}
                      y1={start.y}
                      x2={end.x}
                      y2={end.y}
                      stroke={style.color}
                      strokeWidth={2}
                      strokeDasharray={style.dash}
                      opacity={0.9}
                    >
                      <title>{`${style.label}: ${it.residue} · ${it.distance.toFixed(2)} Å`}</title>
                    </line>
                    {it.type === "pi_stacking" && (
                      <circle cx={start.x} cy={start.y} r={4} fill={style.color} />
                    )}
                    <text
                      x={(start.x + end.x) / 2}
                      y={(start.y + end.y) / 2 - 3}
                      fontSize={9}
                      fill={style.color}
                      textAnchor="middle"
                      paintOrder="stroke"
                      stroke="#fff"
                      strokeWidth={3}
                    >
                      {it.distance.toFixed(1)}
                    </text>
                  </g>
                );
              }),
          )}
          {/* ligand bonds */}
          {data.ligand_2d.bonds.map((b, i) => {
            const a = atoms.get(b.a);
            const c = atoms.get(b.b);
            if (!a || !c) return null;
            const dx = c.x - a.x;
            const dy = c.y - a.y;
            const len = Math.hypot(dx, dy) || 1;
            const nx = (-dy / len) * 3.2;
            const ny = (dx / len) * 3.2;
            if (b.order === 2 || b.order === 3) {
              const offs = b.order === 2 ? [-1, 1] : [-1.6, 0, 1.6];
              return (
                <g key={i}>
                  {offs.map((o) => (
                    <line key={o} x1={a.x + nx * o} y1={a.y + ny * o} x2={c.x + nx * o} y2={c.y + ny * o} stroke="#1f2937" strokeWidth={1.6} />
                  ))}
                </g>
              );
            }
            return <line key={i} x1={a.x} y1={a.y} x2={c.x} y2={c.y} stroke="#1f2937" strokeWidth={1.6} />;
          })}
          {rings.map((ring) => {
            const pts = ring.map((id) => atoms.get(id)).filter(Boolean) as Pt[];
            const ctr = mean(pts);
            const rr = Math.min(...pts.map((p) => Math.hypot(p.x - ctr.x, p.y - ctr.y))) * 0.6;
            return <circle key={ring.join("-")} cx={ctr.x} cy={ctr.y} r={rr} fill="none" stroke="#1f2937" strokeWidth={1.2} />;
          })}
          {/* heteroatom labels */}
          {[...atoms.entries()].map(([id, a]) => {
            if (a.element === "C" && !a.charge) return null;
            const label =
              a.element === "C"
                ? ""
                : `${a.element}${a.hs ? (a.hs > 1 ? `H${a.hs}` : "H") : ""}`;
            const chargeText = a.charge ? `${Math.abs(a.charge) > 1 ? Math.abs(a.charge) : ""}${a.charge > 0 ? "+" : "−"}` : "";
            return (
              <g key={id}>
                {label && <circle cx={a.x} cy={a.y} r={label.length > 1 ? 10 : 8} fill="#fff" />}
                {label && (
                  <text x={a.x} y={a.y + 4.5} fontSize={13} fontWeight={600} textAnchor="middle" fill={ELEMENT_COLOR[a.element] || "#111827"}>
                    {label}
                  </text>
                )}
                {chargeText && (
                  <text x={a.x + 10} y={a.y - 7} fontSize={10} fill="#111827">
                    {chargeText}
                  </text>
                )}
              </g>
            );
          })}
          {/* residue nodes */}
          {nodes.map((n) => {
            const visible = n.items.filter((it) => !hidden.has(it.type));
            const main = (visible[0] || n.items[0]).type;
            const style = INTERACTION_STYLE[main];
            return (
              <g key={n.key} opacity={visible.length ? 1 : 0.35}>
                <rect
                  x={n.pos.x - NODE_W / 2}
                  y={n.pos.y - NODE_H / 2}
                  width={NODE_W}
                  height={NODE_H}
                  rx={NODE_H / 2}
                  fill="#fff"
                  stroke={style.color}
                  strokeWidth={2}
                />
                <text x={n.pos.x} y={n.pos.y + (n.chain ? 0 : 4)} fontSize={12.5} fontWeight={600} textAnchor="middle" fill="#0a2540">
                  {n.label}
                </text>
                {n.chain && (
                  <text x={n.pos.x} y={n.pos.y + 12} fontSize={9} textAnchor="middle" fill="#64748b">
                    chain {n.chain}
                  </text>
                )}
                <title>
                  {n.items
                    .map((it) => `${INTERACTION_STYLE[it.type].label} ${it.distance.toFixed(2)} Å${it.stacking ? ` (${it.stacking})` : ""}`)
                    .join("\n")}
                </title>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="muted" style={{ fontSize: "0.85rem", marginBottom: 0 }}>
        Numbers on the lines are distances in Å (π-stacking: ring centroid to ring centroid). Hover a residue for
        details. Click a legend entry to hide or show that contact type.
      </p>
    </div>
  );
}
