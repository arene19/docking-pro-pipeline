/**
 * Score vs heavy-atom count — the bias, drawn rather than described.
 *
 * Correcting the ranking with a ligand-efficiency column is half the job; the
 * other half is letting a chemist see *why* their raw-score top-10 is the
 * library's ten largest compounds. The scatter plots every scored row against
 * its heavy-atom count, with a least-squares trend and the Pearson r, and says
 * in one line what that means for how they sort.
 *
 * Plain SVG: the app ships no chart library, and this figure needs none.
 */
import { useMemo } from "react";
import { Tip } from "../Tip";
import { scoreSizeBias } from "../sizeBias";
import { DERIVED_COLUMNS_SUMMARY, LIGAND_EFFICIENCY_COLUMN } from "../derivedColumns";

const WIDTH = 520;
const HEIGHT = 300;
const PAD = { top: 16, right: 16, bottom: 44, left: 56 };

function ticks(min: number, max: number, count = 4): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return [min];
  const step = (max - min) / count;
  return Array.from({ length: count + 1 }, (_, i) => min + step * i);
}

export function ScoreSizeBiasCard({
  rows,
  onSortByEfficiency,
}: {
  rows: Record<string, unknown>[];
  /** Offered only when the caller can act on it (the hits table). */
  onSortByEfficiency?: () => void;
}) {
  const bias = useMemo(() => scoreSizeBias(rows), [rows]);

  if (bias.n === 0) {
    return (
      <div className="card">
        <h3>
          Score vs molecular size{" "}
          <Tip text="Docking scores scale with heavy-atom count. This figure shows whether this run's ranking is, in effect, a size ranking." />
        </h3>
        <p className="muted" style={{ margin: 0 }}>
          No scored rows with a heavy-atom count yet. The figure needs docking scores from a
          kcal/mol engine (Vina or Vinardo) and the SMILES the heavy-atom count is read from.
        </p>
      </div>
    );
  }

  const xs = bias.points.map((p) => p.heavyAtoms);
  const ys = bias.points.map((p) => p.score);
  const xMin = Math.min(...xs);
  const xMax = Math.max(...xs);
  const yMin = Math.min(...ys);
  const yMax = Math.max(...ys);
  const xSpan = xMax - xMin || 1;
  const ySpan = yMax - yMin || 1;
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const px = (x: number) => PAD.left + ((x - xMin) / xSpan) * plotW;
  // Score axis is inverted: more negative (better) sits at the top, as it does
  // in the hit table.
  const py = (y: number) => PAD.top + ((y - yMin) / ySpan) * plotH;

  const trendPath = bias.trend
    ? `M ${px(xMin)} ${py(bias.trend.intercept + bias.trend.slope * xMin)} L ${px(xMax)} ${py(
        bias.trend.intercept + bias.trend.slope * xMax,
      )}`
    : null;

  return (
    <div className="card">
      <h3>
        Score vs molecular size{" "}
        <Tip text="Docking scores scale with heavy-atom count. This figure shows whether this run's ranking is, in effect, a size ranking." />
      </h3>
      <p className="muted" style={{ marginTop: 0 }}>
        {DERIVED_COLUMNS_SUMMARY}
      </p>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        width="100%"
        role="img"
        aria-label={`Docking score against heavy-atom count for ${bias.n} compounds`}
        style={{ maxWidth: WIDTH, display: "block" }}
      >
        <rect
          x={PAD.left}
          y={PAD.top}
          width={plotW}
          height={plotH}
          fill="none"
          stroke="var(--border)"
        />
        {ticks(xMin, xMax).map((t) => (
          <g key={`x${t}`}>
            <line
              x1={px(t)}
              y1={PAD.top + plotH}
              x2={px(t)}
              y2={PAD.top + plotH + 4}
              stroke="var(--border-strong)"
            />
            <text x={px(t)} y={PAD.top + plotH + 16} fontSize="10" textAnchor="middle" fill="var(--muted)">
              {Math.round(t)}
            </text>
          </g>
        ))}
        {ticks(yMin, yMax).map((t) => (
          <g key={`y${t}`}>
            <line x1={PAD.left - 4} y1={py(t)} x2={PAD.left} y2={py(t)} stroke="var(--border-strong)" />
            <text x={PAD.left - 7} y={py(t) + 3} fontSize="10" textAnchor="end" fill="var(--muted)">
              {t.toFixed(1)}
            </text>
          </g>
        ))}
        {trendPath && (
          <path d={trendPath} stroke="var(--danger)" strokeWidth="1.5" strokeDasharray="5 3" fill="none" />
        )}
        {bias.points.map((p, i) => (
          <circle
            key={`${p.ligand}@${p.target}@${i}`}
            cx={px(p.heavyAtoms)}
            cy={py(p.score)}
            r="3.5"
            fill="var(--accent)"
            fillOpacity="0.65"
          >
            <title>{`${p.ligand || "(unnamed)"}${p.target ? ` @ ${p.target}` : ""}: ${p.score.toFixed(
              2,
            )} kcal/mol, ${p.heavyAtoms} heavy atoms (${p.engine || "vina"})`}</title>
          </circle>
        ))}
        <text
          x={PAD.left + plotW / 2}
          y={HEIGHT - 6}
          fontSize="11"
          textAnchor="middle"
          fill="var(--ink)"
        >
          Heavy-atom count
        </text>
        <text
          x={-(PAD.top + plotH / 2)}
          y={13}
          fontSize="11"
          textAnchor="middle"
          fill="var(--ink)"
          transform="rotate(-90)"
        >
          Docking score (kcal/mol)
        </text>
      </svg>
      <p style={{ marginBottom: "0.35rem" }}>
        Pearson r{" "}
        <strong data-testid="size-bias-r">{bias.r == null ? "n/a" : bias.r.toFixed(2)}</strong>
        {" · "}n <strong>{bias.n}</strong>
        {bias.trend && (
          <>
            {" · "}trend <strong>{bias.trend.slope.toFixed(3)}</strong> kcal/mol per heavy atom
          </>
        )}
      </p>
      {bias.note ? (
        <div className="warn-banner" data-testid="size-bias-note">
          {bias.note}
          {onSortByEfficiency && (
            <>
              {" "}
              <button type="button" className="linkish" onClick={onSortByEfficiency}>
                Sort the hit table by {LIGAND_EFFICIENCY_COLUMN}
              </button>
            </>
          )}
        </div>
      ) : (
        <p className="muted" style={{ margin: 0 }}>
          {bias.r == null
            ? "Too few comparable rows to measure the size/score relationship (three or more scored rows with heavy-atom counts are needed)."
            : "No strong size bias in this run's scores, which is unusual — check the heavy-atom spread before reading too much into it."}
        </p>
      )}
    </div>
  );
}
