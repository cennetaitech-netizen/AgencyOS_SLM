import type { ChartData } from "../../types";

type Unit = ChartData["unit"];

/** Indian digit grouping (1,23,456) for rupees; the reader's own locale otherwise. */
const localeFor = (currency: string) => (currency === "INR" ? "en-IN" : undefined);

/** A figure the way people read it: ₹72,957.91, 183,333, 2.55%, 3.85×. */
export function formatMetric(v: number | null | undefined, unit: Unit, currency: string): string {
  if (v === null || v === undefined) return "–";
  const locale = localeFor(currency);
  if (unit === "money") {
    try {
      return new Intl.NumberFormat(locale, { style: "currency", currency, maximumFractionDigits: 2 }).format(v);
    } catch {
      return `${v.toLocaleString(locale, { maximumFractionDigits: 2 })} ${currency}`;
    }
  }
  if (unit === "percent") return `${v.toLocaleString(locale, { maximumFractionDigits: 2 })}%`;
  if (unit === "number") return v.toLocaleString(locale, { maximumFractionDigits: 2 });
  if (unit === "ratio") return `${v.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}×`;
  return v.toLocaleString(locale, { maximumFractionDigits: 2 });
}

/** Short form for axis ticks and tight spaces: ₹73K, 1.2M, 2.5%. */
export function formatCompact(v: number | null | undefined, unit: Unit, currency: string): string {
  if (v === null || v === undefined) return "–";
  const locale = localeFor(currency);
  if (unit === "percent") return `${v.toLocaleString(locale, { maximumFractionDigits: 1 })}%`;
  if (unit === "ratio") return `${v.toLocaleString(locale, { maximumFractionDigits: 1 })}×`;
  const compact = Math.abs(v) >= 10_000;
  const opts: Intl.NumberFormatOptions = compact
    ? { notation: "compact", maximumFractionDigits: 1 }
    : { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 0 };
  if (unit === "money") {
    try {
      return new Intl.NumberFormat(locale, { style: "currency", currency, minimumFractionDigits: 0, ...opts }).format(v);
    } catch {
      return v.toLocaleString(locale, opts);
    }
  }
  return v.toLocaleString(locale, opts);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "1 Nov", "w/c 2 Nov", "Nov 2026" for an ISO date at the chart's grain. */
export function formatBucket(iso: string, grain: ChartData["grain"] = "day", long = false): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (grain === "month") return `${MONTHS[m - 1]} ${y}`;
  const day = `${d} ${MONTHS[m - 1]}${long ? ` ${y}` : ""}`;
  return grain === "week" ? (long ? `Week of ${day}` : `w/c ${day}`) : day;
}

export function formatRange(from: string, to: string): string {
  const [fy] = from.split("-");
  const [ty] = to.split("-");
  if (from === to) return formatBucket(from, "day", true);
  return `${formatBucket(from, "day", fy !== ty)} – ${formatBucket(to, "day", true)}`;
}

/** The chart's subtitle: "Last 30 days (27 Oct – 25 Nov 2026) · Acme Foods". */
export function describeRange(data: Pick<ChartData, "range_label" | "date_from" | "date_to" | "scope">): string {
  const dates = formatRange(data.date_from, data.date_to);
  const range = data.range_label ? `${data.range_label} (${dates})` : dates;
  return data.scope ? `${range} · ${data.scope}` : range;
}

/** Round axis ticks from zero up past the largest value. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((s) => s * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let t = 0; t < max + step * 0.999; t += step) ticks.push(Number(t.toPrecision(12)));
  return ticks;
}

/** Series colour by entity, never by rank: each platform keeps its colour on every chart. */
const PLATFORM_SLOTS: Record<string, number> = { google_ads: 1, meta: 2, linkedin: 3, dv360: 4, tiktok: 5, amazon_ads: 6 };
export function seriesColor(key: string, single: boolean, slot?: number | null): string {
  if (single) return "var(--aos-series-1)";
  // A breakdown value (device, age, …) comes with its own fixed slot from the server; null = the "other" colour.
  if (slot !== undefined) return slot ? `var(--aos-series-${slot})` : "var(--aos-series-other)";
  const platformSlot = PLATFORM_SLOTS[key];
  return platformSlot ? `var(--aos-series-${platformSlot})` : "var(--aos-series-other)";
}
