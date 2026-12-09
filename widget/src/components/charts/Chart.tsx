import { useState, type ReactNode } from "react";
import type { ChartData, ChartMetric } from "../../types";
import { describeRange, formatBucket, formatMetric } from "./format";
import { LineChart } from "./LineChart";

const METRIC_LABELS: Record<ChartMetric, string> = {
  spend: "Spend",
  impressions: "Impressions",
  clicks: "Clicks",
  conversions: "Conversions",
  revenue: "Revenue",
  ctr_pct: "CTR",
  cpc: "CPC",
  cpm: "CPM",
  cpa: "CPA",
  roas: "ROAS",
};
const METRIC_UNITS: Record<ChartMetric, ChartData["unit"]> = {
  spend: "money",
  impressions: "count",
  clicks: "count",
  conversions: "count",
  revenue: "money",
  ctr_pct: "percent",
  cpc: "money",
  cpm: "money",
  cpa: "money",
  roas: "ratio",
};
export { METRIC_LABELS };

const GROUP_HEADINGS: Record<string, string> = { campaign: "Campaign", client: "Client", platform: "Platform" };

/** One figure for the period, with the change against the same number of days before it. */
export function StatTile({ data }: { data: ChartData }) {
  const fmt = (v: number | null | undefined) => formatMetric(v, data.unit, data.currency);
  const ch = data.change_pct;
  const direction = ch === null || ch === undefined ? null : ch > 0 ? "up" : ch < 0 ? "down" : "flat";
  const tone =
    direction === null || direction === "flat" || data.up_is_good === null || data.up_is_good === undefined
      ? "neutral"
      : (direction === "up") === data.up_is_good
        ? "good"
        : "bad";
  const days =
    data.previous_from && data.previous_to
      ? Math.round((Date.parse(data.previous_to) - Date.parse(data.previous_from)) / 86_400_000) + 1
      : null;
  return (
    <div className="aos-stat">
      <div className="aos-stat__value">{fmt(data.value)}</div>
      {data.previous !== undefined && days !== null && (
        <div className={`aos-stat__delta aos-stat__delta--${tone}`}>
          {direction === null ? (
            <>No figures for the {days} days before</>
          ) : direction === "flat" ? (
            <>No change on the {days} days before</>
          ) : (
            <>
              <span aria-hidden="true">{direction === "up" ? "▲" : "▼"}</span> {direction === "up" ? "Up" : "Down"}{" "}
              {Math.abs(ch as number).toLocaleString(undefined, { maximumFractionDigits: 1 })}% on the {days} days before
            </>
          )}
          <span className="aos-muted"> ({fmt(data.previous)})</span>
        </div>
      )}
    </div>
  );
}

/** A measure by campaign, client or platform: thin horizontal bars, biggest first, value at the tip. */
export function BarChart({ data }: { data: ChartData }) {
  const bars = data.bars ?? [];
  const max = Math.max(0, ...bars.map((b) => b.value ?? 0));
  return (
    <ul className="aos-bars" aria-label={data.title}>
      {bars.map((b) => {
        const share = max > 0 && b.value ? b.value / max : 0;
        const value = formatMetric(b.value, data.unit, data.currency);
        return (
          <li key={b.key} className="aos-bars__row" tabIndex={0} aria-label={`${b.name}: ${b.value == null ? "no value" : value}`}>
            <span className="aos-bars__name" title={b.name}>
              {b.name}
            </span>
            <span className="aos-bars__track">
              {/* Nothing to draw for a missing or zero value (e.g. impression share on a PMax campaign). */}
              {share > 0 && (
                <span
                  className={`aos-bars__bar${b.other ? " aos-bars__bar--other" : ""}`}
                  style={{ width: `calc((100% - 7.5em) * ${share.toFixed(4)})` }}
                />
              )}
              <span className="aos-bars__value">{value}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** The same figures as rows and columns (every chart has one). */
export function ChartTable({ data }: { data: ChartData }) {
  // Core measures have fixed units; extra fields bring theirs (a table's extra columns, or the chart's own measure).
  const unitOf = (metric: string): ChartData["unit"] => {
    const core = METRIC_UNITS[metric as ChartMetric];
    if (core) return core;
    const extra = data.column_units?.[metric];
    if (extra && extra !== "text") return extra;
    return metric === data.metric ? data.unit : "number";
  };
  const fmt = (v: number | string | null | undefined, metric: string = data.metric) =>
    typeof v === "string" ? v : formatMetric(v, unitOf(metric), data.currency);
  if (data.kind === "line") {
    const series = data.series ?? [];
    return (
      <div className="aos-table-wrap">
        <table className="aos-table aos-table--figures">
          <thead>
            <tr>
              <th scope="col">{data.grain === "week" ? "Week of" : data.grain === "month" ? "Month" : "Date"}</th>
              {series.map((s) => (
                <th key={s.key} scope="col">
                  {series.length === 1 ? data.metric_label : s.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.x ?? []).map((x, i) => (
              <tr key={x}>
                <th scope="row">{formatBucket(x, data.grain, true)}</th>
                {series.map((s) => (
                  <td key={s.key}>{fmt(s.values[i])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (data.kind === "bar") {
    return (
      <div className="aos-table-wrap">
        <table className="aos-table aos-table--figures">
          <thead>
            <tr>
              <th scope="col">{GROUP_HEADINGS[data.spec.group ?? "campaign"]}</th>
              <th scope="col">{data.metric_label}</th>
            </tr>
          </thead>
          <tbody>
            {(data.bars ?? []).map((b) => (
              <tr key={b.key}>
                <th scope="row">{b.name}</th>
                <td>{fmt(b.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (data.kind === "table") {
    const cols = data.columns ?? [];
    return (
      <div className="aos-table-wrap">
        <table className="aos-table aos-table--figures">
          <thead>
            <tr>
              <th scope="col">{GROUP_HEADINGS[data.spec.group ?? "campaign"]}</th>
              {cols.map((c) => (
                <th key={c} scope="col">
                  {METRIC_LABELS[c as ChartMetric] ?? data.column_labels?.[c] ?? c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(data.rows ?? []).map((r) => (
              <tr key={r.key}>
                <th scope="row">{r.name}</th>
                {cols.map((c) => (
                  <td key={c}>{fmt(r[c], c)}</td>
                ))}
              </tr>
            ))}
          </tbody>
          {data.totals && (
            <tfoot>
              <tr>
                <th scope="row">Total</th>
                {cols.map((c) => (
                  <td key={c}>{fmt(data.totals?.[c], c)}</td>
                ))}
              </tr>
            </tfoot>
          )}
        </table>
        {data.rows_truncated && <p className="aos-muted">Showing the 50 with the most spend.</p>}
      </div>
    );
  }
  return null;
}

export interface ChartCardProps {
  data: ChartData;
  /** Extra controls in the card's footer (e.g. "Add to dashboard", tile menu). */
  actions?: ReactNode;
  /** Refetching: keep showing the last figures, dimmed. */
  busy?: boolean;
  /** On a dashboard the filter row already shows the dates: the subtitle then names only the client or campaign. */
  hideRange?: boolean;
}

/** A chart with its title, date range and a table view. */
export function ChartCard({ data, actions, busy, hideRange }: ChartCardProps) {
  const [asTable, setAsTable] = useState(false);
  const canToggle = data.kind === "line" || data.kind === "bar";
  let body: ReactNode;
  if (data.note) body = <p className="aos-chart__note">{data.note}</p>;
  else if (data.kind === "number") body = <StatTile data={data} />;
  else if (data.kind === "table" || asTable) body = <ChartTable data={data} />;
  else if (data.kind === "line") body = <LineChart data={data} />;
  else body = <BarChart data={data} />;
  return (
    <figure className={`aos-chart aos-chart--${data.kind}`} aria-busy={busy || undefined}>
      <figcaption className="aos-chart__head">
        <span className="aos-chart__title">{data.title}</span>
        {(!hideRange || data.scope || data.level) && (
          <span className="aos-chart__sub" title={data.data_as_of ? `Data as of ${new Date(data.data_as_of).toLocaleString()}` : undefined}>
            {[hideRange ? data.scope : describeRange(data), data.level ? `from ${data.level.toLowerCase()} rows` : null]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
      </figcaption>
      {body}
      {(canToggle && !data.note) || actions ? (
        <div className="aos-chart__foot">
          {canToggle && !data.note && (
            <button type="button" className="aos-btn aos-btn--link" onClick={() => setAsTable((t) => !t)}>
              {asTable ? "Show chart" : "Show table"}
            </button>
          )}
          {actions}
        </div>
      ) : null}
    </figure>
  );
}

