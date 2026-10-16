import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { addDays, dateLabel, inr } from "../format";

export type Scn = "base" | "stressed" | "severe";
export type Daily = Record<Scn, number[]>;
export type Receipt = { day: number; amount: number; customer: string; invoice_id: string };
export type Outflow = { day: number; amount: number; label: string; deferrable: boolean };
export type Events = { outflows: Outflow[]; receipts: Record<Scn, Receipt[]> };

const SCN: Scn[] = ["base", "stressed", "severe"];
const NAME: Record<Scn, string> = { base: "Base", stressed: "Stressed", severe: "Severe" };
const DESC: Record<Scn, string> = { base: "usual payment delays", stressed: "late payers slip further", severe: "stressed plus 15 days" };
const COLOR: Record<Scn, string> = { base: "var(--sc-base)", stressed: "var(--sc-stressed)", severe: "var(--sc-severe)" };
// Colour is never the only cue: each scenario also has its own dash pattern and a direct label at the line end.
const DASH: Record<Scn, string | undefined> = { base: undefined, stressed: "7 4", severe: "1.5 4" };
const WIDTH: Record<Scn, number> = { base: 2.8, stressed: 2.3, severe: 2.6 };

const M = { l: 62, r: 78, t: 24, b: 26 };
const PH = 248; // plot height
const LANE = 64; // money in / out lane
const MINI = 40; // overview strip
const MIN_SPAN = 7;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
function niceStep(raw: number): number {
  const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}
/** Step-after vertices: a balance holds until the next day it changes. */
function stepPoints(arr: number[], i0: number, i1: number): [number, number][] {
  const pts: [number, number][] = [[i0, arr[i0]]];
  for (let d = i0 + 1; d <= i1; d++) {
    pts.push([d, arr[d - 1]]);
    if (arr[d] !== arr[d - 1]) pts.push([d, arr[d]]);
  }
  return pts;
}

export function RunwayChart({
  daily, asOf, buffer, horizon, events, crisisDay,
}: {
  daily: Daily; asOf: string; buffer: number; horizon: number; events?: Events; crisisDay: Partial<Record<Scn, number | null>>;
}) {
  const n = Math.min(horizon, daily.base.length - 1);
  const wrap = useRef<HTMLDivElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const [w, setW] = useState(900);
  const [view, setView] = useState<[number, number]>([0, n]);
  const [hidden, setHidden] = useState<Set<Scn>>(new Set());
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const drag = useRef<null | { kind: "plot" | "mini-move" | "mini-l" | "mini-r"; x: number; a: number; b: number }>(null);

  useEffect(() => setView([0, n]), [n, asOf]);
  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(340, Math.floor(e.contentRect.width))));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  const iw = w - M.l - M.r;
  const [a, b] = view;
  const span = b - a;
  const plotTop = M.t;
  const laneTop = plotTop + PH + M.b + 6;
  const miniTop = laneTop + (events ? LANE : 0) + 26;
  const H = miniTop + MINI + 10;
  const x = (d: number) => M.l + ((d - a) / span) * iw;
  const mx = (d: number) => M.l + (d / n) * iw;
  const visible = SCN.filter((s) => !hidden.has(s));
  const shown = visible.length ? visible : SCN;

  const setClamped = useCallback((na: number, nb: number) => {
    const sp = clamp(nb - na, MIN_SPAN, n);
    const aa = clamp(na, 0, n - sp);
    setView([aa, aa + sp]);
  }, [n]);
  const zoomAt = useCallback((f: number, center: number) => {
    setView(([va, vb]) => {
      const na = center - (center - va) * f, nb = center + (vb - center) * f;
      const sp = clamp(nb - na, MIN_SPAN, n);
      const aa = clamp(center - ((center - va) / (vb - va)) * sp, 0, n - sp);
      return [aa, aa + sp];
    });
  }, [n]);

  // Wheel: ctrl/cmd + scroll (or trackpad pinch) zooms; horizontal scroll / shift + scroll pans; plain vertical scroll scrolls the page.
  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const rect = el.getBoundingClientRect();
      const px = e.clientX - rect.left;
      if (px < M.l || px > M.l + iw) return;
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        setView(([va, vb]) => {
          const c = va + ((px - M.l) / iw) * (vb - va);
          const f = Math.exp(e.deltaY * 0.004);
          const sp = clamp((vb - va) * f, MIN_SPAN, n);
          const aa = clamp(c - ((c - va) / (vb - va)) * sp, 0, n - sp);
          return [aa, aa + sp];
        });
      } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {
        e.preventDefault();
        const dx = (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) / iw;
        setView(([va, vb]) => {
          const sp = vb - va;
          const aa = clamp(va + dx * sp, 0, n - sp);
          return [aa, aa + sp];
        });
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [iw, n]);

  const dayAt = (clientX: number) => {
    const r = svgRef.current!.getBoundingClientRect();
    return a + ((clientX - r.left - M.l) / iw) * span;
  };

  // ---- scales
  const i0 = Math.max(0, Math.floor(a)), i1 = Math.min(n, Math.ceil(b));
  const { yMin, yMax, ticks } = useMemo(() => {
    const vals: number[] = [buffer];
    for (const s of shown) for (let d = i0; d <= i1; d++) vals.push(daily[s][d]);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (lo < 0) hi = Math.max(hi, 0);
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.12;
    lo -= pad; hi += pad;
    const step = niceStep((hi - lo) / 5);
    const t0 = Math.floor(lo / step) * step, t1 = Math.ceil(hi / step) * step;
    const t: number[] = [];
    for (let v = t0; v <= t1 + step / 2; v += step) t.push(v);
    return { yMin: t0, yMax: t1, ticks: t };
  }, [daily, shown.join(), i0, i1, buffer]);
  const y = (v: number) => plotTop + (1 - (v - yMin) / (yMax - yMin)) * PH;

  /** Balances hold flat, then ease into the next level across the day they change (soft step). */
  const path = (arr: number[], X = x, Y = y, from = i0, to = i1) => {
    let p = `M${X(from).toFixed(1)},${Y(arr[from]).toFixed(1)}`;
    for (let d = from + 1; d <= to; d++) {
      if (arr[d] === arr[d - 1]) continue;
      const xa = X(d - 1), xb = X(d), xm = (xa + xb) / 2;
      p += `L${xa.toFixed(1)},${Y(arr[d - 1]).toFixed(1)}C${xm.toFixed(1)},${Y(arr[d - 1]).toFixed(1)} ${xm.toFixed(1)},${Y(arr[d]).toFixed(1)} ${xb.toFixed(1)},${Y(arr[d]).toFixed(1)}`;
    }
    return p + `L${X(to).toFixed(1)},${Y(arr[to]).toFixed(1)}`;
  };
  const areaPath = (arr: number[]) => `${path(arr)}L${x(i1).toFixed(1)},${plotTop + PH}L${x(i0).toFixed(1)},${plotTop + PH}Z`;
  const bandPath = useMemo(() => {
    const up = shown.map((s) => daily[s]);
    const mx_ = Array.from({ length: n + 1 }, (_, d) => Math.max(...up.map((r) => r[d])));
    const mn_ = Array.from({ length: n + 1 }, (_, d) => Math.min(...up.map((r) => r[d])));
    const hi = stepPoints(mx_, i0, i1), lo = stepPoints(mn_, i0, i1).reverse();
    return [...hi, ...lo].map(([d, v], i) => `${i ? "L" : "M"}${x(d).toFixed(1)},${y(v).toFixed(1)}`).join("") + "Z";
  }, [daily, shown.join(), a, b, yMin, yMax, w]);

  // x ticks
  const stepDays = span <= 16 ? 1 : span <= 31 ? 2 : span <= 62 ? 7 : 14;
  const xTicks: number[] = [];
  for (let d = Math.ceil(a / stepDays) * stepDays; d <= b + 1e-6; d += stepDays) xTicks.push(d);

  // end labels (collision-free)
  const edge = Math.min(n, Math.floor(b));
  const labels = shown.map((s) => ({ s, y: y(daily[s][edge]) })).sort((p, q) => p.y - q.y);
  for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + 15);

  // lane
  const laneRec = events ? events.receipts[shown.includes("base") ? "base" : shown[0]] : [];
  const laneOut = events ? events.outflows : [];
  const laneMax = Math.max(1, ...laneRec.filter((r) => r.day >= a - 1 && r.day <= b + 1).map((r) => r.amount), ...laneOut.filter((r) => r.day >= a - 1 && r.day <= b + 1).map((r) => r.amount));
  const laneMid = laneTop + LANE / 2;
  const barW = clamp((iw / span) * 0.62, 3, 16);
  const barH = (amt: number) => Math.max(3, (amt / laneMax) * (LANE / 2 - 4));

  // hover content
  const hd = hover === null ? null : clamp(Math.round(hover), 0, n);
  const hoverEvents = hd === null || !events ? null : {
    out: events.outflows.filter((o) => o.day === hd),
    rec: SCN.map((s) => [s, events.receipts[s].filter((r) => r.day === hd)] as const).filter(([, r]) => r.length),
  };

  // ---- pointer interaction
  const onPlotDown = (e: React.PointerEvent) => {
    (e.target as Element).setPointerCapture(e.pointerId);
    drag.current = { kind: "plot", x: e.clientX, a, b };
  };
  const onPlotMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (d && d.kind === "plot") {
      const dd = -((e.clientX - d.x) / iw) * (d.b - d.a);
      setClamped(d.a + dd, d.b + dd);
      setHover(null);
    } else setHover(dayAt(e.clientX));
  };
  const onUp = (e: React.PointerEvent) => {
    drag.current = null;
    try { (e.target as Element).releasePointerCapture(e.pointerId); } catch { /* ignore */ }
  };
  const miniDay = (clientX: number) => {
    const r = svgRef.current!.getBoundingClientRect();
    return ((clientX - r.left - M.l) / iw) * n;
  };
  const onMiniDown = (e: React.PointerEvent) => {
    (e.target as Element).setPointerCapture(e.pointerId);
    const d = miniDay(e.clientX);
    const edgePx = 8 / iw * n;
    if (Math.abs(d - a) < edgePx) drag.current = { kind: "mini-l", x: e.clientX, a, b };
    else if (Math.abs(d - b) < edgePx) drag.current = { kind: "mini-r", x: e.clientX, a, b };
    else if (d > a && d < b) drag.current = { kind: "mini-move", x: e.clientX, a, b };
    else { setClamped(d - span / 2, d + span / 2); drag.current = { kind: "mini-move", x: e.clientX, a: d - span / 2, b: d + span / 2 }; }
  };
  const onMiniMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || d.kind === "plot") return;
    const dd = ((e.clientX - d.x) / iw) * n;
    if (d.kind === "mini-move") setClamped(d.a + dd, d.b + dd);
    else if (d.kind === "mini-l") setClamped(Math.min(d.a + dd, d.b - MIN_SPAN), d.b);
    else setClamped(d.a, Math.max(d.b + dd, d.a + MIN_SPAN));
  };
  const onKey = (e: React.KeyboardEvent) => {
    const step = span * 0.12;
    if (e.key === "ArrowRight") { setClamped(a + step, b + step); e.preventDefault(); }
    else if (e.key === "ArrowLeft") { setClamped(a - step, b - step); e.preventDefault(); }
    else if (e.key === "+" || e.key === "=") zoomAt(0.7, (a + b) / 2);
    else if (e.key === "-") zoomAt(1 / 0.7, (a + b) / 2);
    else if (e.key === "0" || e.key === "Home") setView([0, n]);
  };

  const zoomed = span < n - 0.01;
  const tipLeft = hd === null ? 0 : x(hd) > M.l + iw * 0.62 ? x(hd) - 236 : x(hd) + 14;
  const dateOf = (d: number) => dateLabel(addDays(asOf, d), true);

  return (
    <div className="rc" ref={wrap}>
      <div className="rc-head">
        <div className="rc-legend" role="group" aria-label="Scenarios">
          {SCN.map((s) => (
            <button key={s} className={`rc-chip ${hidden.has(s) ? "off" : ""}`} aria-pressed={!hidden.has(s)} title={`${NAME[s]}: ${DESC[s]}. Click to ${hidden.has(s) ? "show" : "hide"}.`}
              onClick={() => setHidden((h) => { const nx = new Set(h); nx.has(s) ? nx.delete(s) : nx.add(s); return nx; })}>
              <svg width="22" height="8" aria-hidden><line x1="1" x2="21" y1="4" y2="4" stroke={COLOR[s]} strokeWidth={WIDTH[s]} strokeDasharray={DASH[s]} strokeLinecap="round" /></svg>
              {NAME[s]}
            </button>
          ))}
        </div>
        <div className="rc-tools">
          <span className="rc-hint">{zoomed ? `${Math.round(span)} days in view` : "Drag to pan · Ctrl + scroll to zoom"}</span>
          <button className="rc-btn" onClick={() => zoomAt(1 / 0.6, (a + b) / 2)} aria-label="Zoom out" disabled={!zoomed}>−</button>
          <button className="rc-btn" onClick={() => zoomAt(0.6, (a + b) / 2)} aria-label="Zoom in" disabled={span <= MIN_SPAN + 0.01}>+</button>
          <button className="rc-btn wide" onClick={() => setView([0, n])} disabled={!zoomed}>Reset</button>
        </div>
      </div>

      <svg ref={svgRef} width={w} height={H} tabIndex={0} onKeyDown={onKey} role="img" className="rc-svg"
        aria-label={`Projected cash balance for the next ${n} days in three scenarios. Use arrow keys to pan, plus and minus to zoom.`}
        onPointerLeave={() => !drag.current && setHover(null)}>
        <defs>
          <clipPath id="rc-plot"><rect x={M.l} y={plotTop - 2} width={iw} height={PH + 4} /></clipPath>
          <clipPath id="rc-reveal"><rect key={asOf + n} x={M.l} y={0} height={H} width={iw} className="rc-reveal" /></clipPath>
          <linearGradient id="rc-area" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--sc-base)" stopOpacity="0.26" /><stop offset="1" stopColor="var(--sc-base)" stopOpacity="0" />
          </linearGradient>
          <clipPath id="rc-lane"><rect x={M.l} y={laneTop} width={iw} height={LANE} /></clipPath>
        </defs>

        {/* grid + y axis */}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={M.l} x2={M.l + iw} y1={y(t)} y2={y(t)} className="rc-grid" />
            <text x={M.l - 10} y={y(t) + 4} textAnchor="end" className="rc-tick">{inr(t, { short: true })}</text>
          </g>
        ))}
        {xTicks.map((d) => (
          <text key={d} x={x(d)} y={plotTop + PH + 18} textAnchor="middle" className="rc-tick">{d === 0 ? "Today" : dateLabel(addDays(asOf, d))}</text>
        ))}

        <g clipPath="url(#rc-plot)">
          {/* below-buffer zone */}
          <rect x={M.l} y={y(buffer)} width={iw} height={Math.max(0, plotTop + PH - y(buffer))} className="rc-danger" />
          <line x1={M.l} x2={M.l + iw} y1={y(buffer)} y2={y(buffer)} className="rc-buffer" />
          {yMin < 0 && <line x1={M.l} x2={M.l + iw} y1={y(0)} y2={y(0)} className="rc-zero" />}
          {/* range between scenarios */}
          <path d={bandPath} className="rc-band" />
          {/* outflow markers */}
          {laneOut.filter((o) => o.day >= a && o.day <= b).map((o, i) => (
            <line key={i} x1={x(o.day)} x2={x(o.day)} y1={plotTop} y2={plotTop + PH} className="rc-flag" />
          ))}
          <g clipPath="url(#rc-reveal)">
            {shown.includes("base") && <path d={areaPath(daily.base)} fill="url(#rc-area)" />}
            {SCN.filter((s) => shown.includes(s)).reverse().map((s) => (
              <path key={s} d={path(daily[s])} fill="none" stroke={COLOR[s]} strokeWidth={WIDTH[s]} strokeDasharray={DASH[s]} strokeLinecap="round" strokeLinejoin="round" className={`rc-line ${s}`} />
            ))}
          </g>
          {shown.map((s) => {
            const d = crisisDay[s];
            if (d === null || d === undefined || d < a || d > b) return null;
            return <g key={s}><circle cx={x(d)} cy={y(daily[s][d])} r={6} fill="none" stroke={COLOR[s]} strokeWidth={1.5} className="rc-pulse" /><circle cx={x(d)} cy={y(daily[s][d])} r={4.5} fill={COLOR[s]} className="rc-dot" /></g>;
          })}
          {hd !== null && <line x1={x(hd)} x2={x(hd)} y1={plotTop} y2={plotTop + PH} className="rc-cross" />}
          {hd !== null && shown.map((s) => <circle key={s} cx={x(hd)} cy={y(daily[s][hd])} r={4} fill={COLOR[s]} className="rc-dot" />)}
        </g>

        {/* outflow labels */}
        {(() => {
          let lastRight = -1e9;
          return laneOut.filter((o) => o.day >= a && o.day <= b).map((o, i) => {
            const label = `${o.label} ${inr(o.amount, { short: true })}`;
            const wpx = label.length * 6.7 + 14;
            const left = Math.min(x(o.day) + 4, M.l + iw - wpx);
            if (left < lastRight + 6) return null;
            lastRight = left + wpx;
            return (
              <g key={i} transform={`translate(${left},${plotTop - 20})`}>
                <rect width={wpx} height={17} rx={4} className="rc-flaglabel" />
                <text x={6} y={12} className="rc-flagtext">{label}</text>
              </g>
            );
          });
        })()}

        {/* direct labels, ordered so they never overlap */}
        {labels.map(({ s, y: ly }) => (
          <text key={s} x={M.l + iw + 8} y={ly + 4} className="rc-end" fill="currentColor">
            <tspan fill={COLOR[s]}>● </tspan>{NAME[s]}
          </text>
        ))}
        <text x={M.l + 6} y={y(buffer) - 5} className="rc-bufferlabel">Minimum buffer {inr(buffer, { short: true })}</text>

        {/* money in / out lane */}
        {events && (
          <g>
            <text x={M.l - 10} y={laneMid - 8} textAnchor="end" className="rc-tick">In</text>
            <text x={M.l - 10} y={laneMid + 16} textAnchor="end" className="rc-tick">Out</text>
            <line x1={M.l} x2={M.l + iw} y1={laneMid} y2={laneMid} className="rc-grid" />
            <g clipPath="url(#rc-lane)">
              {laneRec.map((r, i) => (r.day < a - 1 || r.day > b + 1 ? null :
                <rect key={`r${i}`} x={x(r.day) - barW / 2} y={laneMid - barH(r.amount)} width={barW} height={barH(r.amount)} rx={2} className={`rc-in ${hd === r.day ? "hot" : ""}`} />))}
              {laneOut.map((o, i) => (o.day < a - 1 || o.day > b + 1 ? null :
                <rect key={`o${i}`} x={x(o.day) - barW / 2} y={laneMid} width={barW} height={barH(o.amount)} rx={2} className={`rc-out ${hd === o.day ? "hot" : ""}`} />))}
            </g>
          </g>
        )}

        {/* overview strip: drag the window, or its edges */}
        <g>
          <rect x={M.l} y={miniTop} width={iw} height={MINI} rx={6} className="rc-minibg" />
          {(() => {
            const all = SCN.flatMap((s) => daily[s]);
            const lo = Math.min(...all, buffer), hi = Math.max(...all, buffer);
            const my = (v: number) => miniTop + 4 + (1 - (v - lo) / (hi - lo || 1)) * (MINI - 8);
            return (
              <>
                <path d={path(daily.base, mx, my, 0, n)} className="rc-mini base" fill="none" />
                <path d={path(daily.severe, mx, my, 0, n)} className="rc-mini severe" fill="none" />
                <line x1={M.l} x2={M.l + iw} y1={my(buffer)} y2={my(buffer)} className="rc-minibuf" />
              </>
            );
          })()}
          <rect x={mx(a)} y={miniTop} width={Math.max(6, mx(b) - mx(a))} height={MINI} rx={6} className="rc-window" />
          <rect x={mx(a) - 3} y={miniTop + 8} width={5} height={MINI - 16} rx={2.5} className="rc-handle" />
          <rect x={mx(b) - 2} y={miniTop + 8} width={5} height={MINI - 16} rx={2.5} className="rc-handle" />
          <rect x={M.l - 6} y={miniTop} width={iw + 12} height={MINI} fill="transparent" style={{ cursor: "ew-resize", touchAction: "none" }}
            onPointerDown={onMiniDown} onPointerMove={onMiniMove} onPointerUp={onUp} />
          <text x={M.l} y={miniTop + MINI + 0} dy={-MINI - 6} className="rc-tick">Whole period</text>
        </g>

        {/* interaction surface for the plot */}
        <rect x={M.l} y={plotTop} width={iw} height={PH + (events ? LANE + M.b + 6 : 0) + (events ? 0 : 0)} fill="transparent" style={{ cursor: drag.current ? "grabbing" : "crosshair", touchAction: "pan-y" }}
          onPointerDown={onPlotDown} onPointerMove={onPlotMove} onPointerUp={onUp} onDoubleClick={() => setView([0, n])} />
      </svg>

      {hd !== null && (
        <div className="rc-tip" style={{ left: tipLeft, top: 62 }} role="status">
          <div className="rc-tip-d">{hd === 0 ? "Today" : dateOf(hd)}{hd > 0 && <span> · in {hd} day{hd === 1 ? "" : "s"}</span>}</div>
          {shown.map((s) => (
            <div className="rc-tip-r" key={s}>
              <span><i style={{ background: COLOR[s] }} />{NAME[s]}</span>
              <b className={daily[s][hd] < buffer ? "low" : ""}>{inr(daily[s][hd])}</b>
            </div>
          ))}
          {hoverEvents && hoverEvents.out.map((o, i) => <div className="rc-tip-e out" key={i}>Out · {o.label} {inr(o.amount)}</div>)}
          {hoverEvents && hoverEvents.rec.map(([s, r]) => r.slice(0, 2).map((x_, i) => <div className="rc-tip-e in" key={s + i}>In ({NAME[s].toLowerCase()}) · {x_.customer} {inr(x_.amount)}</div>))}
        </div>
      )}

      <div className="rc-foot">
        <button className="rc-link" onClick={() => setTable((t) => !t)} aria-expanded={table}>{table ? "Hide table" : "View as table"}</button>
      </div>
      {table && (
        <div className="rc-table">
          <table className="t">
            <thead><tr><th>Date</th>{SCN.map((s) => <th key={s} className="num">{NAME[s]}</th>)}</tr></thead>
            <tbody>
              {Array.from({ length: Math.floor(n / 7) + 1 }, (_, k) => k * 7).map((d) => (
                <tr key={d}><td>{d === 0 ? "Today" : dateOf(d)}</td>{SCN.map((s) => <td key={s} className="num" style={{ color: daily[s][d] < buffer ? "var(--sc-severe)" : undefined }}>{inr(daily[s][d])}</td>)}</tr>
              ))}
            </tbody>
          </table>
          {laneOut.length > 0 && <p className="hint" style={{ padding: "10px 20px" }}>Scheduled outflows: {laneOut.map((o) => `${o.label} ${inr(o.amount)} on ${dateOf(o.day)}`).join("; ")}.</p>}
        </div>
      )}
    </div>
  );
}
