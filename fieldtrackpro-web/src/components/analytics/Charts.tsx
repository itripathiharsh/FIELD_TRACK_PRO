import React, { useState } from 'react';
import { formatMoney } from '../../utils/money';
import { short } from './chartUtils';

/**
 * Small SVG charts for the Statistics & Analytics page (no chart library in the app).
 * Colours: the validated reference palette (categorical order fixed, ordered data on one blue ramp).
 * Every chart has a legend, a hover tooltip and a table view, so nothing depends on colour alone.
 */
const GRID = '#e1e0d9';
const MUTED = '#898781';

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/** Top-rounded bar anchored to the baseline. */
function barPath(x: number, y: number, w: number, h: number, r = 4): string {
  if (h <= 0) return '';
  const rr = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

export const Legend: React.FC<{ items: Array<{ label: string; color: string }> }> = ({ items }) => (
  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-on-surface-variant" role="list">
    {items.map((i) => (
      <span key={i.label} className="flex items-center gap-1.5" role="listitem">
        <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: i.color }} />
        {i.label}
      </span>
    ))}
  </div>
);

interface Tip { x: number; y: number; lines: string[] }
const Tooltip: React.FC<{ tip: Tip | null }> = ({ tip }) =>
  tip ? (
    <div className="pointer-events-none absolute z-10 rounded-md border border-outline-variant bg-surface px-2 py-1.5 text-[11px] text-on-surface shadow-md"
         style={{ left: tip.x, top: tip.y, transform: 'translate(-50%, -110%)' }} role="tooltip">
      {tip.lines.map((l, i) => <div key={i} className={i === 0 ? 'font-semibold' : ''}>{l}</div>)}
    </div>
  ) : null;

export interface Series { name: string; color: string; values: number[] }

/** Vertical grouped bars: one group per category, one bar per series. One y-axis only. */
export const GroupedBars: React.FC<{
  categories: string[]; series: Series[]; height?: number; testId?: string; format?: (v: number) => string;
}> = ({ categories, series, height = 220, testId, format = formatMoney }) => {
  const [tip, setTip] = useState<Tip | null>(null);
  const W = Math.max(320, categories.length * (series.length * 18 + 28) + 56);
  const H = height, L = 56, B = 24, T = 8;
  const max = niceMax(Math.max(0, ...series.flatMap((s) => s.values)));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const groupW = (W - L - 8) / Math.max(categories.length, 1);
  const barW = Math.min(28, (groupW - 12) / Math.max(series.length, 1) - 2);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  return (
    <div className="relative overflow-x-auto" data-testid={testId} onMouseLeave={() => setTip(null)}>
      <svg width={W} height={H} role="img" aria-label={`${series.map((s) => s.name).join(' and ')} by ${categories.join(', ')}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - 4} y1={y(t)} y2={y(t)} stroke={GRID} strokeWidth={1} />
            <text x={L - 6} y={y(t) + 3} textAnchor="end" fontSize={10} fill={MUTED}>{short(t)}</text>
          </g>
        ))}
        {categories.map((c, ci) => {
          const gx = L + ci * groupW + (groupW - (barW + 2) * series.length) / 2;
          return (
            <g key={c}>
              {series.map((s, si) => {
                const v = s.values[ci] || 0;
                const x = gx + si * (barW + 2);
                return <path key={s.name} d={barPath(x, y(v), barW, H - B - y(v))} fill={s.color} />;
              })}
              {/* hit target: the whole group column, bigger than the bars */}
              <rect x={L + ci * groupW} y={T} width={groupW} height={H - T - B} fill="transparent"
                    onMouseMove={(e) => {
                      const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                      setTip({ x: e.clientX - box.left, y: e.clientY - box.top,
                        lines: [c, ...series.map((s) => `${s.name}: ${format(s.values[ci] || 0)}`)] });
                    }} />
              <text x={L + ci * groupW + groupW / 2} y={H - 8} textAnchor="middle" fontSize={10} fill={MUTED}>{c}</text>
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
};

export interface Slice { label: string; value: number; color: string }

/** Donut with the total in the middle and a legend that carries the value and share of each slice. */
export const Donut: React.FC<{ slices: Slice[]; center: string; centerSub?: string; testId?: string }> = ({ slices, center, centerSub, testId }) => {
  const [active, setActive] = useState<number | null>(null);
  const total = slices.reduce((s, x) => s + Math.max(x.value, 0), 0);
  const R = 70, r = 46, C = 80;
  let a0 = -Math.PI / 2;
  const arcs = slices.map((s) => {
    const frac = total > 0 ? Math.max(s.value, 0) / total : 0;
    const a1 = a0 + frac * Math.PI * 2;
    const gap = frac > 0.01 && slices.length > 1 ? 0.012 : 0;     // surface gap between slices
    const p = (ang: number, rad: number) => [C + rad * Math.cos(ang), C + rad * Math.sin(ang)];
    const [x0, y0] = p(a0 + gap, R), [x1, y1] = p(a1 - gap, R), [x2, y2] = p(a1 - gap, r), [x3, y3] = p(a0 + gap, r);
    const large = a1 - a0 > Math.PI ? 1 : 0;
    const d = frac >= 0.9999
      ? `M${C},${C - R}A${R},${R} 0 1 1 ${C - 0.01},${C - R}L${C - 0.01},${C - r}A${r},${r} 0 1 0 ${C},${C - r}Z`
      : `M${x0},${y0}A${R},${R} 0 ${large} 1 ${x1},${y1}L${x2},${y2}A${r},${r} 0 ${large} 0 ${x3},${y3}Z`;
    a0 = a1;
    return { d, frac };
  });
  return (
    <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-start" data-testid={testId}>
      <svg width={160} height={160} role="img" aria-label={slices.map((s) => `${s.label} ${total ? Math.round((s.value / total) * 100) : 0}%`).join(', ')}>
        {arcs.map((a, i) => a.frac > 0 && (
          <path key={slices[i].label} d={a.d} fill={slices[i].color} opacity={active == null || active === i ? 1 : 0.35}
                onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}>
            <title>{`${slices[i].label}: ${formatMoney(slices[i].value)} (${(a.frac * 100).toFixed(1)}%)`}</title>
          </path>
        ))}
        <text x={C} y={C - 2} textAnchor="middle" fontSize={13} fontWeight={700} fill="currentColor">{center}</text>
        {centerSub && <text x={C} y={C + 14} textAnchor="middle" fontSize={10} fill={MUTED}>{centerSub}</text>}
      </svg>
      <ul className="min-w-0 flex-1 space-y-1 text-xs">
        {slices.map((s, i) => (
          <li key={s.label} className={`flex items-center justify-between gap-3 rounded px-1 ${active === i ? 'bg-surface-container-low' : ''}`}
              onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)}>
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: s.color }} />
              <span className="truncate">{s.label}</span>
            </span>
            <span className="whitespace-nowrap text-on-surface-variant">
              {formatMoney(s.value)} · <b className="text-on-surface">{total ? ((s.value / total) * 100).toFixed(1) : '0.0'}%</b>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
};

/** Horizontal bars: one row per item, one bar per series; value label at the end of the first bar. */
export const HBars: React.FC<{
  rows: Array<{ label: string; values: number[]; note?: string }>; series: Array<{ name: string; color: string }>; testId?: string;
}> = ({ rows, series, testId }) => {
  const [tip, setTip] = useState<Tip | null>(null);
  const max = niceMax(Math.max(0, ...rows.flatMap((r) => r.values)));
  const barH = 10, rowH = series.length * (barH + 2) + 12, L = 150, W = 560;
  return (
    <div className="relative overflow-x-auto" data-testid={testId} onMouseLeave={() => setTip(null)}>
      <svg width={W} height={rows.length * rowH + 4} role="img" aria-label={rows.map((r) => r.label).join(', ')}>
        {rows.map((row, ri) => {
          const y0 = ri * rowH + 4;
          return (
            <g key={row.label + ri}>
              <text x={L - 8} y={y0 + (series.length * (barH + 2)) / 2 + 3} textAnchor="end" fontSize={11} fill="currentColor">
                {row.label.length > 22 ? `${row.label.slice(0, 21)}…` : row.label}
              </text>
              {series.map((s, si) => {
                const w = ((W - L - 70) * (row.values[si] || 0)) / max;
                const y = y0 + si * (barH + 2);
                return (
                  <g key={s.name}>
                    <path d={w > 0 ? `M${L},${y}H${L + w - 4}Q${L + w},${y} ${L + w},${y + 4}V${y + barH - 4}Q${L + w},${y + barH} ${L + w - 4},${y + barH}H${L}Z` : ''} fill={s.color} />
                    {si === 0 && <text x={L + w + 6} y={y + barH - 1} fontSize={10} fill={MUTED}>{short(row.values[si] || 0)}{row.note ? ` · ${row.note}` : ''}</text>}
                  </g>
                );
              })}
              <rect x={0} y={y0 - 2} width={W} height={rowH - 4} fill="transparent"
                    onMouseMove={(e) => {
                      const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                      setTip({ x: e.clientX - box.left, y: e.clientY - box.top,
                        lines: [row.label, ...series.map((s, si) => `${s.name}: ${formatMoney(row.values[si] || 0)}`), ...(row.note ? [row.note] : [])] });
                    }} />
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
};

/** The table view of any chart (accessibility, printing, exact numbers). */
export const DataTable: React.FC<{ head: string[]; rows: Array<Array<string | number>>; testId?: string }> = ({ head, rows, testId }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-xs" data-testid={testId}>
      <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
        <tr>{head.map((h, i) => <th key={h} className={`px-2 py-1 ${i ? 'text-right' : 'text-left'}`}>{h}</th>)}</tr>
      </thead>
      <tbody className="divide-y divide-surface-container-highest">
        {rows.map((r, ri) => (
          <tr key={ri}>{r.map((c, ci) => <td key={ci} className={`px-2 py-1 ${ci ? 'text-right' : ''}`}>{c}</td>)}</tr>
        ))}
      </tbody>
    </table>
  </div>
);
