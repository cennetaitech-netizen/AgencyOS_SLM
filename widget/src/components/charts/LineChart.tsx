import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from "react";
import type { ChartData } from "../../types";
import { formatBucket, formatCompact, formatMetric, niceTicks, seriesColor } from "./format";

const HEIGHT = 200;
const M = { top: 16, right: 12, bottom: 26, left: 60 };

function useWidth(ref: RefObject<HTMLDivElement | null>): number {
  const [width, setWidth] = useState(560);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.floor(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return width;
}

/** A measure over time: 2px lines, a crosshair that snaps to the nearest date, one readout for every line. */
export function LineChart({ data }: { data: ChartData }) {
  const x = data.x ?? [];
  const series = data.series ?? [];
  const wrap = useRef<HTMLDivElement>(null);
  const width = useWidth(wrap);
  const [active, setActive] = useState<number | null>(null);
  // A chart split by platform keeps its legend even when only one platform has data.
  const single = series.length === 1 && !data.spec.split_by;

  const values = series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const ticks = niceTicks(Math.max(0, ...values));
  const top = ticks[ticks.length - 1] || 1;
  const iw = width - M.left - M.right;
  const ih = HEIGHT - M.top - M.bottom;
  const px = (i: number) => M.left + (x.length <= 1 ? iw / 2 : (i * iw) / (x.length - 1));
  const py = (v: number) => M.top + ih - (v / top) * ih;
  const fmt = (v: number | null) => formatMetric(v, data.unit, data.currency);

  const every = Math.max(1, Math.ceil(x.length / Math.max(2, Math.floor(iw / 70))));
  const xTicks = x.map((_, i) => i).filter((i) => i % every === 0);

  const indexAt = (clientX: number, svg: SVGSVGElement) => {
    const left = svg.getBoundingClientRect().left;
    const ratio = x.length <= 1 ? 0 : (clientX - left - M.left) / iw;
    return Math.min(x.length - 1, Math.max(0, Math.round(ratio * (x.length - 1))));
  };
  const onMove = (e: PointerEvent<SVGSVGElement>) => setActive(indexAt(e.clientX, e.currentTarget));
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    const last = x.length - 1;
    const cur = active ?? (e.key === "ArrowLeft" ? last + 1 : -1);
    const next = { ArrowRight: cur + 1, ArrowLeft: cur - 1, Home: 0, End: last }[e.key];
    if (e.key === "Escape") setActive(null);
    if (next === undefined) return;
    e.preventDefault();
    setActive(Math.min(last, Math.max(0, next)));
  };

  const paths = series.map((s) => {
    let d = "";
    const dots: number[] = [];
    s.values.forEach((v, i) => {
      if (v === null) return;
      const startsSegment = i === 0 || s.values[i - 1] === null;
      d += `${startsSegment ? "M" : "L"}${px(i).toFixed(1)},${py(v).toFixed(1)}`;
      const isolated = startsSegment && (i === s.values.length - 1 || s.values[i + 1] === null);
      if (isolated) dots.push(i);
    });
    return { s, d, dots };
  });

  const lastIdx = x.length - 1;
  const endValue = series.length === 1 ? series[0].values[lastIdx] : null;
  const tipLeft = active !== null ? px(active) : 0;
  const tipOnLeft = active !== null && tipLeft > width / 2;

  return (
    <div className="aos-line" ref={wrap}>
      {!single && (
        <ul className="aos-legend" aria-label="Lines">
          {series.map((s) => (
            <li key={s.key}>
              <span className="aos-legend__line" style={{ background: seriesColor(s.key, false, s.slot) }} aria-hidden="true" />
              {s.name}
            </li>
          ))}
        </ul>
      )}
      <div className="aos-line__plot">
      <svg
        width={width}
        height={HEIGHT}
        role="img"
        aria-label={`${data.title}. Line chart of ${series.map((s) => s.name).join(", ")}. Use the arrow keys to read each ${data.grain ?? "day"}, or show the table.`}
        tabIndex={0}
        onPointerMove={onMove}
        onPointerLeave={() => setActive(null)}
        onKeyDown={onKey}
        onBlur={() => setActive(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="aos-grid" x1={M.left} x2={width - M.right} y1={py(t)} y2={py(t)} />
            <text className="aos-axis" x={M.left - 8} y={py(t)} dy="0.32em" textAnchor="end">
              {formatCompact(t, data.unit, data.currency)}
            </text>
          </g>
        ))}
        <line className="aos-baseline" x1={M.left} x2={width - M.right} y1={py(0)} y2={py(0)} />
        {xTicks.map((i) => (
          <text key={i} className="aos-axis" x={px(i)} y={HEIGHT - 6} textAnchor={i === 0 && x.length > 1 ? "start" : "middle"}>
            {formatBucket(x[i], data.grain)}
          </text>
        ))}
        {paths.map(({ s, d, dots }) => (
          <g key={s.key} style={{ color: seriesColor(s.key, single, s.slot) }}>
            <path className="aos-line__path" d={d} />
            {dots.map((i) => (
              <circle key={i} className="aos-line__dot" cx={px(i)} cy={py(s.values[i] as number)} r={4} />
            ))}
          </g>
        ))}
        {endValue !== null && endValue !== undefined && active === null && (
          <text className="aos-line__end" x={px(lastIdx)} y={py(endValue) - 10} textAnchor={x.length > 1 ? "end" : "middle"}>
            {fmt(endValue)}
          </text>
        )}
        {active !== null && (
          <g>
            <line className="aos-crosshair" x1={px(active)} x2={px(active)} y1={M.top} y2={M.top + ih} />
            {series.map((s) =>
              s.values[active] === null ? null : (
                <circle
                  key={s.key}
                  className="aos-line__dot aos-line__dot--active"
                  style={{ color: seriesColor(s.key, single, s.slot) }}
                  cx={px(active)}
                  cy={py(s.values[active] as number)}
                  r={4}
                />
              ),
            )}
          </g>
        )}
      </svg>
      {active !== null && (
        <div
          className="aos-tooltip"
          role="status"
          style={{ left: tipLeft, top: M.top, transform: tipOnLeft ? "translateX(calc(-100% - 12px))" : "translateX(12px)" }}
        >
          <div className="aos-tooltip__head">{formatBucket(x[active], data.grain, true)}</div>
          {series.map((s) => (
            <div key={s.key} className="aos-tooltip__row">
              <span className="aos-legend__line" style={{ background: seriesColor(s.key, single, s.slot) }} aria-hidden="true" />
              <strong>{fmt(s.values[active])}</strong>
              {!single && <span className="aos-muted">{s.name}</span>}
            </div>
          ))}
        </div>
      )}
      </div>
    </div>
  );
}
