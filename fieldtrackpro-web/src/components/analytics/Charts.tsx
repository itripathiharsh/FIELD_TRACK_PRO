import React, { useId, useMemo, useRef, useState } from 'react';
import { formatMoney } from '../../utils/money';
import { short } from './chartUtils';

/**
 * SVG charts for the Statistics & Analytics page (no chart library in the app).
 * Modern look: responsive width, soft dashed grid, rounded marks, smooth curves, gradient area, animated hover.
 * Hover always shows the data of the exact mark under the pointer (slice, bar, point) - never a fixed summary.
 * Colours: the validated reference palette (categorical order fixed; ordered data on one blue ramp).
 * Every chart has a legend and a table view elsewhere on the card, so nothing depends on colour alone.
 */
const GRID = '#e7e6e0';
const MUTED = '#8a8984';

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function topRounded(x: number, y: number, w: number, h: number, r = 6): string {
  if (h <= 0.5 || w <= 0) return '';
  const rr = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

function rightRounded(x: number, y: number, w: number, h: number, r = 5): string {
  if (w <= 0.5) return '';
  const rr = Math.min(r, h / 2, w);
  return `M${x},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h - rr}Q${x + w},${y + h} ${x + w - rr},${y + h}H${x}Z`;
}

/** Smooth path through points (monotone-ish cubic). */
function smooth(pts: Array<[number, number]>): string {
  if (!pts.length) return '';
  if (pts.length === 1) return `M${pts[0][0]},${pts[0][1]}`;
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[i + 1];
    const cx = (x0 + x1) / 2;
    d += `C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
  }
  return d;
}

export const Legend: React.FC<{ items: Array<{ label: string; color: string; dashed?: boolean }> }> = ({ items }) => (
  <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-on-surface-variant" role="list">
    {items.map((i) => (
      <span key={i.label} className="flex items-center gap-1.5" role="listitem">
        {i.dashed
          ? <span className="inline-block w-4 border-t-2 border-dashed" style={{ borderColor: i.color }} />
          : <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: i.color }} />}
        {i.label}
      </span>
    ))}
  </div>
);

interface TipLine { label: string; value: string; color?: string; dashed?: boolean }
interface Tip { x: number; y: number; title: string; lines: TipLine[] }

const Tooltip: React.FC<{ tip: Tip | null; width: number }> = ({ tip, width }) => {
  if (!tip) return null;
  const left = Math.min(Math.max(tip.x, 90), Math.max(width - 90, 90));
  return (
    <div className="pointer-events-none absolute z-20 min-w-[150px] rounded-xl border border-outline-variant/60 bg-surface/95 px-3 py-2 text-[11px] text-on-surface shadow-lg backdrop-blur transition-all duration-75"
         style={{ left, top: tip.y, transform: 'translate(-50%, calc(-100% - 12px))' }} role="tooltip">
      <div className="mb-1 font-semibold">{tip.title}</div>
      {tip.lines.map((l) => (
        <div key={l.label} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-on-surface-variant">
            {l.color && (l.dashed
              ? <span className="inline-block w-3 border-t-2 border-dashed" style={{ borderColor: l.color }} />
              : <span className="inline-block h-2 w-2 rounded-full" style={{ background: l.color }} />)}
            {l.label}
          </span>
          <span className="font-semibold tabular-nums">{l.value}</span>
        </div>
      ))}
    </div>
  );
};

/** Measures the container so SVGs fill the card width. */
function useWidth(min = 300): [React.RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(min);
  React.useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setW(Math.max(min, Math.floor(el.clientWidth)));
    update();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [min]);
  return [ref, w];
}

function local(e: React.MouseEvent, el: HTMLElement | null) {
  const box = el?.getBoundingClientRect();
  return { x: e.clientX - (box?.left || 0), y: e.clientY - (box?.top || 0) };
}

export interface Series { name: string; color: string; values: number[] }

/** Vertical grouped bars. Hovering a bar shows THAT bar (series, category, value); the others fade. One y-axis. */
export const GroupedBars: React.FC<{
  categories: string[]; series: Series[]; height?: number; testId?: string; format?: (v: number) => string; axis?: (v: number) => string;
}> = ({ categories, series, height = 240, testId, format = formatMoney, axis = short }) => {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState<Tip | null>(null);
  const [hover, setHover] = useState<{ c: number; s: number } | null>(null);
  const H = height, L = 52, B = 26, T = 10, R = 8;
  const max = niceMax(Math.max(0, ...series.flatMap((s) => s.values)));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const groupW = (W - L - R) / Math.max(categories.length, 1);
  const barW = Math.max(4, Math.min(34, (groupW * 0.72) / Math.max(series.length, 1) - 3));
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  return (
    <div ref={ref} className="relative w-full" data-testid={testId} onMouseLeave={() => { setTip(null); setHover(null); }}>
      <svg width={W} height={H} role="img" aria-label={`${series.map((s) => s.name).join(', ')} by ${categories.join(', ')}`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={GRID} strokeDasharray={t ? '3 4' : undefined} />
            <text x={L - 8} y={y(t) + 3} textAnchor="end" fontSize={10} fill={MUTED}>{axis(t)}</text>
          </g>
        ))}
        {categories.map((c, ci) => {
          const gx = L + ci * groupW + (groupW - (barW + 3) * series.length + 3) / 2;
          return (
            <g key={c}>
              {series.map((s, si) => {
                const v = s.values[ci] || 0;
                const x = gx + si * (barW + 3);
                const on = !hover || (hover.c === ci && hover.s === si);
                return (
                  <g key={s.name}>
                    <path d={topRounded(x, y(v), barW, H - B - y(v))} fill={s.color} opacity={on ? 1 : 0.28}
                          style={{ transition: 'opacity 120ms' }} />
                    {/* hit target: full column height of this bar, wider than the bar */}
                    <rect x={x - 1.5} y={T} width={barW + 3} height={H - T - B} fill="transparent" data-testid={testId ? `${testId}-bar-${ci}-${si}` : undefined}
                          onMouseMove={(e) => {
                            const p = local(e, ref.current);
                            setHover({ c: ci, s: si });
                            setTip({ x: p.x, y: Math.min(p.y, y(v) + 4), title: `${s.name} · ${c}`, lines: [{ label: s.name, value: format(v), color: s.color }] });
                          }} />
                  </g>
                );
              })}
              <text x={L + ci * groupW + groupW / 2} y={H - 8} textAnchor="middle" fontSize={10}
                    fill={hover?.c === ci ? 'currentColor' : MUTED} fontWeight={hover?.c === ci ? 600 : 400}>{c}</text>
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} width={W} />
    </div>
  );
};

export interface Slice { label: string; value: number; color: string }

/** Donut: hovering a slice (or its legend row) pops it out and puts ITS label, amount and share in the centre. */
export const Donut: React.FC<{ slices: Slice[]; center: string; centerSub?: string; testId?: string }> = ({ slices, center, centerSub, testId }) => {
  const [active, setActive] = useState<number | null>(null);
  const total = slices.reduce((s, x) => s + Math.max(x.value, 0), 0);
  const S = 200, C = S / 2, R = 86, r = 60;
  const arcs = useMemo(() => {
    let a0 = -Math.PI / 2;
    return slices.map((s) => {
      const frac = total > 0 ? Math.max(s.value, 0) / total : 0;
      const a1 = a0 + frac * Math.PI * 2;
      const out = { a0, a1, frac };
      a0 = a1;
      return out;
    });
  }, [slices, total]);
  const path = (a0: number, a1: number, ro: number, ri: number) => {
    const gap = arcs.length > 1 ? 0.014 : 0;
    const s0 = a0 + gap, s1 = Math.max(a1 - gap, s0 + 0.0001);
    if (a1 - a0 >= Math.PI * 2 - 0.0001) {
      return `M${C},${C - ro}A${ro},${ro} 0 1 1 ${C - 0.01},${C - ro}L${C - 0.01},${C - ri}A${ri},${ri} 0 1 0 ${C},${C - ri}Z`;
    }
    const p = (ang: number, rad: number) => `${C + rad * Math.cos(ang)},${C + rad * Math.sin(ang)}`;
    const large = s1 - s0 > Math.PI ? 1 : 0;
    return `M${p(s0, ro)}A${ro},${ro} 0 ${large} 1 ${p(s1, ro)}L${p(s1, ri)}A${ri},${ri} 0 ${large} 0 ${p(s0, ri)}Z`;
  };
  const act = active != null ? slices[active] : null;
  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center" data-testid={testId}>
      <svg width={S} height={S} viewBox={`0 0 ${S} ${S}`} role="img" className="shrink-0"
           aria-label={slices.map((s) => `${s.label} ${total ? ((s.value / total) * 100).toFixed(1) : 0}%`).join(', ')}
           onMouseLeave={() => setActive(null)}>
        {arcs.map((a, i) => a.frac > 0 && (
          <path key={slices[i].label} d={path(a.a0, a.a1, active === i ? R + 7 : R, r)} fill={slices[i].color}
                opacity={active == null || active === i ? 1 : 0.35} style={{ transition: 'opacity 120ms' }}
                data-testid={testId ? `${testId}-slice-${i}` : undefined}
                onMouseEnter={() => setActive(i)} />
        ))}
        <text x={C} y={C - 10} textAnchor="middle" fontSize={11} fill={MUTED} data-testid={testId ? `${testId}-center-label` : undefined}>
          {act ? (act.label.length > 18 ? `${act.label.slice(0, 17)}…` : act.label) : (centerSub || 'Total')}
        </text>
        <text x={C} y={C + 10} textAnchor="middle" fontSize={18} fontWeight={700} fill="currentColor" data-testid={testId ? `${testId}-center-value` : undefined}>
          {act ? short(act.value) : center}
        </text>
        {act && total > 0 && (
          <text x={C} y={C + 27} textAnchor="middle" fontSize={11} fontWeight={600} fill={act.color}>
            {((act.value / total) * 100).toFixed(1)}%
          </text>
        )}
      </svg>
      <ul className="w-full min-w-0 flex-1 space-y-0.5 text-xs">
        {slices.map((s, i) => (
          <li key={s.label} tabIndex={0}
              className={`flex cursor-default items-center justify-between gap-3 rounded-lg px-2 py-1 outline-none transition-colors ${active === i ? 'bg-surface-container-low' : ''}`}
              onMouseEnter={() => setActive(i)} onMouseLeave={() => setActive(null)} onFocus={() => setActive(i)} onBlur={() => setActive(null)}>
            <span className="flex min-w-0 items-center gap-2">
              <span className="inline-block h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: s.color }} />
              <span className="truncate">{s.label}</span>
            </span>
            <span className="whitespace-nowrap tabular-nums text-on-surface-variant">
              {short(s.value)} <b className="ml-1 text-on-surface">{total ? ((s.value / total) * 100).toFixed(1) : '0.0'}%</b>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
};

/**
 * This period vs the previous one on the same x positions (e.g. day 1..31 of this month vs last month):
 * the current series as a gradient area, the previous as a dashed line; a crosshair shows both values at the pointer.
 */
export const LineCompare: React.FC<{
  x: Array<string | number>; current: Array<number | null>; previous: Array<number | null>;
  currentLabel: string; previousLabel: string; color?: string; height?: number; testId?: string; xTitle?: (x: string | number) => string;
}> = ({ x, current, previous, currentLabel, previousLabel, color = '#2a78d6', height = 240, testId, xTitle = (v) => String(v) }) => {
  const gid = useId().replace(/:/g, '');
  const [ref, W] = useWidth();
  const [idx, setIdx] = useState<number | null>(null);
  const H = height, L = 52, B = 24, T = 14, R = 14;
  const max = niceMax(Math.max(0, ...current.map((v) => v || 0), ...previous.map((v) => v || 0)));
  const xs = (i: number) => L + ((W - L - R) * i) / Math.max(x.length - 1, 1);
  const ys = (v: number) => T + (H - T - B) * (1 - v / max);
  const cur: Array<[number, number]> = current.map((v, i) => (v == null ? null : [xs(i), ys(v)] as [number, number])).filter(Boolean) as Array<[number, number]>;
  const prev: Array<[number, number]> = previous.map((v, i) => (v == null ? null : [xs(i), ys(v)] as [number, number])).filter(Boolean) as Array<[number, number]>;
  const area = cur.length ? `${smooth(cur)}L${cur[cur.length - 1][0]},${H - B}L${cur[0][0]},${H - B}Z` : '';
  const lastCur = cur[cur.length - 1];
  const step = Math.max(1, Math.ceil(x.length / 8));
  const tip: Tip | null = idx == null ? null : {
    x: xs(idx), y: ys(Math.max(current[idx] || 0, previous[idx] || 0)), title: xTitle(x[idx]),
    lines: [
      { label: currentLabel, value: current[idx] == null ? '—' : formatMoney(current[idx] as number), color },
      { label: previousLabel, value: previous[idx] == null ? '—' : formatMoney(previous[idx] as number), color: MUTED, dashed: true },
      ...(current[idx] != null && previous[idx] ? [{ label: 'Change', value: `${(((current[idx] as number) - (previous[idx] as number)) / (previous[idx] as number) * 100).toFixed(1)}%` }] : []),
    ],
  };
  return (
    <div ref={ref} className="relative w-full" data-testid={testId} onMouseLeave={() => setIdx(null)}>
      <svg width={W} height={H} role="img" aria-label={`${currentLabel} compared with ${previousLabel}`}
           onMouseMove={(e) => {
             const p = local(e, ref.current);
             const i = Math.round(((p.x - L) / Math.max(W - L - R, 1)) * (x.length - 1));
             setIdx(Math.min(Math.max(i, 0), x.length - 1));
           }}>
        <defs>
          <linearGradient id={`g${gid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.28} />
            <stop offset="100%" stopColor={color} stopOpacity={0.02} />
          </linearGradient>
        </defs>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={ys(t * max)} y2={ys(t * max)} stroke={GRID} strokeDasharray={t ? '3 4' : undefined} />
            <text x={L - 8} y={ys(t * max) + 3} textAnchor="end" fontSize={10} fill={MUTED}>{short(t * max)}</text>
          </g>
        ))}
        {x.map((v, i) => (i % step === 0 || i === x.length - 1) && (
          <text key={i} x={xs(i)} y={H - 6} textAnchor="middle" fontSize={10} fill={MUTED}>{String(v)}</text>
        ))}
        <path d={smooth(prev)} fill="none" stroke={MUTED} strokeWidth={2} strokeDasharray="5 5" strokeLinecap="round" />
        <path d={area} fill={`url(#g${gid})`} />
        <path d={smooth(cur)} fill="none" stroke={color} strokeWidth={2.5} strokeLinecap="round" />
        {lastCur && idx == null && <circle cx={lastCur[0]} cy={lastCur[1]} r={4.5} fill={color} stroke="white" strokeWidth={2} />}
        {idx != null && (
          <g>
            <line x1={xs(idx)} x2={xs(idx)} y1={T} y2={H - B} stroke={MUTED} strokeDasharray="2 3" />
            {previous[idx] != null && <circle cx={xs(idx)} cy={ys(previous[idx] as number)} r={4} fill="white" stroke={MUTED} strokeWidth={2} />}
            {current[idx] != null && <circle cx={xs(idx)} cy={ys(current[idx] as number)} r={4.5} fill={color} stroke="white" strokeWidth={2} />}
          </g>
        )}
      </svg>
      <Tooltip tip={tip} width={W} />
    </div>
  );
};

/** Simple line with points (e.g. collection rate by month). Hover a point to read it. */
export const LineChart: React.FC<{
  categories: string[]; values: Array<number | null>; label: string; color?: string; format?: (v: number) => string;
  axisMax?: number; height?: number; testId?: string; target?: { value: number; label: string };
}> = ({ categories, values, label, color = '#2a78d6', format = (v) => `${v}`, axisMax, height = 220, testId, target }) => {
  const [ref, W] = useWidth();
  const [idx, setIdx] = useState<number | null>(null);
  const H = height, L = 44, B = 24, T = 14, R = 14;
  const max = axisMax ?? niceMax(Math.max(0, ...values.map((v) => v || 0), target?.value || 0));
  const xs = (i: number) => L + ((W - L - R) * (categories.length > 1 ? i : 0.5)) / Math.max(categories.length - 1, 1);
  const ys = (v: number) => T + (H - T - B) * (1 - Math.min(v, max) / max);
  const pts = values.map((v, i) => (v == null ? null : [xs(i), ys(v)] as [number, number]));
  const valid = pts.filter(Boolean) as Array<[number, number]>;
  return (
    <div ref={ref} className="relative w-full" data-testid={testId} onMouseLeave={() => setIdx(null)}>
      <svg width={W} height={H} role="img" aria-label={label}>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={ys(t * max)} y2={ys(t * max)} stroke={GRID} strokeDasharray={t ? '3 4' : undefined} />
            <text x={L - 8} y={ys(t * max) + 3} textAnchor="end" fontSize={10} fill={MUTED}>{format(Math.round(t * max))}</text>
          </g>
        ))}
        {target && (
          <g>
            <line x1={L} x2={W - R} y1={ys(target.value)} y2={ys(target.value)} stroke="#0ca30c" strokeDasharray="6 4" strokeWidth={1.5} />
            <text x={W - R} y={ys(target.value) - 5} textAnchor="end" fontSize={10} fill="#0a7d0a">{target.label}</text>
          </g>
        )}
        <path d={smooth(valid)} fill="none" stroke={color} strokeWidth={2.5} strokeLinecap="round" />
        {pts.map((p, i) => p && (
          <g key={i}>
            <circle cx={p[0]} cy={p[1]} r={idx === i ? 6 : 4} fill={color} stroke="white" strokeWidth={2} style={{ transition: 'r 120ms' }} />
            <rect x={p[0] - 16} y={T} width={32} height={H - T - B} fill="transparent" data-testid={testId ? `${testId}-point-${i}` : undefined}
                  onMouseEnter={() => setIdx(i)} />
          </g>
        ))}
        {categories.map((c, i) => <text key={c} x={xs(i)} y={H - 6} textAnchor="middle" fontSize={10} fill={idx === i ? 'currentColor' : MUTED}>{c}</text>)}
      </svg>
      <Tooltip width={W} tip={idx == null || values[idx] == null ? null : {
        x: xs(idx), y: ys(values[idx] as number), title: categories[idx], lines: [{ label, value: format(values[idx] as number), color }],
      }} />
    </div>
  );
};

/** Horizontal bars, one row per item; hovering a bar shows that bar's value. Optional click selects a row. */
export const HBars: React.FC<{
  rows: Array<{ label: string; values: number[]; note?: string; id?: string }>; series: Array<{ name: string; color: string }>;
  testId?: string; onSelect?: (id: string) => void; selected?: string | null; chips?: Array<React.ReactNode>;
}> = ({ rows, series, testId, onSelect, selected, chips }) => {
  const [ref, W] = useWidth();
  const [tip, setTip] = useState<Tip | null>(null);
  const [hover, setHover] = useState<{ r: number; s: number } | null>(null);
  const max = niceMax(Math.max(0, ...rows.flatMap((r) => r.values)));
  const barH = series.length > 1 ? 9 : 14, gap = 3, rowH = series.length * (barH + gap) + 14;
  const L = Math.min(170, Math.max(110, W * 0.28)), RIGHT = chips ? 130 : 78;
  const bw = (v: number) => ((W - L - RIGHT) * v) / max;
  return (
    <div ref={ref} className="relative w-full" data-testid={testId} onMouseLeave={() => { setTip(null); setHover(null); }}>
      <svg width={W} height={rows.length * rowH + 4} role="img" aria-label={rows.map((r) => r.label).join(', ')}>
        {rows.map((row, ri) => {
          const y0 = ri * rowH + 6;
          const isSel = selected != null && row.id === selected;
          return (
            <g key={(row.id || row.label) + ri} style={{ cursor: onSelect ? 'pointer' : 'default' }}
               onClick={() => onSelect && row.id && onSelect(row.id)}>
              {isSel && <rect x={0} y={y0 - 5} width={W} height={rowH - 2} rx={8} fill="#2a78d6" opacity={0.08} />}
              <text x={L - 10} y={y0 + (series.length * (barH + gap)) / 2 + 2} textAnchor="end" fontSize={11}
                    fontWeight={isSel ? 700 : 500} fill="currentColor">
                {row.label.length > 24 ? `${row.label.slice(0, 23)}…` : row.label}
              </text>
              <rect x={L} y={y0} width={W - L - RIGHT} height={series.length * (barH + gap) - gap} rx={5} fill="#f1f0eb" />
              {series.map((s, si) => {
                const v = row.values[si] || 0;
                const y = y0 + si * (barH + gap);
                const on = !hover || (hover.r === ri && hover.s === si);
                return (
                  <g key={s.name}>
                    <path d={rightRounded(L, y, bw(v), barH)} fill={s.color} opacity={on ? 1 : 0.3} style={{ transition: 'opacity 120ms' }} />
                    <rect x={L} y={y - 1} width={W - L - RIGHT} height={barH + 2} fill="transparent"
                          data-testid={testId ? `${testId}-bar-${ri}-${si}` : undefined}
                          onMouseMove={(e) => {
                            const p = local(e, ref.current);
                            setHover({ r: ri, s: si });
                            setTip({ x: p.x, y: y, title: row.label, lines: [{ label: s.name, value: formatMoney(v), color: s.color }, ...(row.note ? [{ label: 'Note', value: row.note }] : [])] });
                          }} />
                  </g>
                );
              })}
              <text x={W - RIGHT + 8} y={y0 + barH - 2} fontSize={10.5} fontWeight={600} fill="currentColor">{short(row.values[0] || 0)}</text>
              {chips?.[ri] && <foreignObject x={W - RIGHT + 54} y={y0 - 3} width={76} height={20}>{chips[ri]}</foreignObject>}
              {!chips && row.note && <text x={W - RIGHT + 8} y={y0 + barH + 10} fontSize={9.5} fill={MUTED}>{row.note}</text>}
            </g>
          );
        })}
      </svg>
      <Tooltip tip={tip} width={W} />
    </div>
  );
};

/** Tiny trend line for a headline card. */
export const Sparkline: React.FC<{ values: number[]; color?: string }> = ({ values, color = '#2a78d6' }) => {
  const W = 96, H = 28;
  if (values.length < 2) return null;
  const max = Math.max(...values), min = Math.min(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => [(W * i) / (values.length - 1), H - 3 - ((H - 6) * (v - min)) / span] as [number, number]);
  return (
    <svg width={W} height={H} aria-hidden="true">
      <path d={smooth(pts)} fill="none" stroke={color} strokeWidth={1.8} strokeLinecap="round" />
      <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r={2.5} fill={color} />
    </svg>
  );
};

/** The table view of any chart (accessibility, printing, exact numbers). */
export const DataTable: React.FC<{ head: string[]; rows: Array<Array<string | number>>; testId?: string }> = ({ head, rows, testId }) => (
  <div className="overflow-x-auto">
    <table className="w-full text-xs" data-testid={testId}>
      <thead className="text-[10px] uppercase tracking-wider text-on-surface-variant">
        <tr>{head.map((h, i) => <th key={h} className={`px-2 py-1.5 ${i ? 'text-right' : 'text-left'}`}>{h}</th>)}</tr>
      </thead>
      <tbody className="divide-y divide-surface-container-highest">
        {rows.map((r, ri) => (
          <tr key={ri}>{r.map((c, ci) => <td key={ci} className={`px-2 py-1.5 tabular-nums ${ci ? 'text-right' : ''}`}>{c}</td>)}</tr>
        ))}
      </tbody>
    </table>
  </div>
);
