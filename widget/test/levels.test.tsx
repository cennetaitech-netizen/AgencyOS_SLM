import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ChartCard } from "../src/components/charts/Chart";
import { DashboardsPage } from "../src/components/DashboardsPage";
import { DataPage } from "../src/components/DataPage";
import type { Breakdown, CatalogueField, ChartData, ImportPreview } from "../src/types";
import { fakeApi } from "./fakeApi";

const SUMMARY = {
  clients: 1, campaigns: 1, daily_rows: 2, date_from: "2026-11-01", date_to: "2026-11-02", updated_at: null, total_spend: 340,
  can_edit: true, can_delete: true, assistant_reads_this_data: true, platforms: [{ id: "google_ads", label: "Google Ads" }],
  fields: ["date", "client", "campaign", "campaign_id", "platform", "spend", "impressions", "clicks", "conversions", "revenue"],
  max_upload_bytes: 10_000_000,
};

const preview = (over: Partial<ImportPreview> = {}): ImportPreview => ({
  import_id: "imp1", filename: "keywords.csv", status: "preview",
  header: ["Day", "Campaign", "Ad group", "Keyword", "Cost", "Theme"],
  mapping: { date: "Day", client: null, campaign: "Campaign", campaign_id: null, platform: null, spend: "Cost", impressions: null, clicks: null, conversions: null, revenue: null },
  unmapped_columns: [], missing_required: [], blocking: null, needs: [],
  rows_in_file: 5, rows_ok: 5, rows_rejected: 0, rows_skipped: 0, daily_rows: 2, rows_combined: 0,
  date_from: "2026-11-01", date_to: "2026-11-02", totals: { spend: 340, impressions: 0, clicks: 0, conversions: 0, revenue: 0 },
  campaigns: [], errors: [], errors_total: 0, warnings: [], sample: [],
  level: "Ad group × Keyword", detail_rows: 5,
  breakdowns: [
    { column: "Ad group", key: "ad_group", label: "Ad group", auto: false, values: 2, sample: ["Core", "Sale"] },
    { column: "Keyword", key: "keyword", label: "Keyword", auto: false, values: 2, sample: ["zest shoes", "zest sale"] },
  ],
  extra_fields: [
    { column: "Theme", key: "theme", label: "Theme", unit: "text", aggregation: "last", weight: null, how: "latest value", filled: 5, new: true },
  ],
  skipped_columns: [],
  ...over,
});

const DIM = (key: string, label: string, aliases: string[]): CatalogueField => ({
  key, label, unit: "text", aggregation: "last", weight: null, how: "a breakdown: rows are split by it", platforms: ["google_ads"],
  aliases, description: null, hidden: false, is_dimension: true, core: false, updated_at: "2026-12-09T10:00:00Z",
});
const BREAKDOWNS: Breakdown[] = [
  { key: "device", label: "Device", levels: ["Device"], top_values: ["Mobile", "Desktop", "Tablet"], can_split_lines: true },
  { key: "keyword", label: "Keyword", levels: ["Ad group × Keyword"], top_values: ["zest shoes", "zest sale"], can_split_lines: false },
];
const FIELDS = {
  core: [{ key: "spend", label: "Spend", unit: "money", how: "added up", core: true }],
  fields: [
    DIM("device", "Device", ["Device"]),
    DIM("keyword", "Keyword", ["Keyword", "Search keyword"]),
    {
      key: "quality_score", label: "Quality score", unit: "number", aggregation: "weighted_avg", weight: "impressions",
      how: "average weighted by impressions", platforms: ["google_ads"], aliases: ["Quality score"], description: null,
      hidden: false, is_dimension: false, core: false, updated_at: "2026-12-09T10:00:00Z",
    } as CatalogueField,
  ],
  breakdowns: BREAKDOWNS,
  can_edit: true,
};

describe("levels and breakdowns", () => {
  it("shows the file's level and lets the user change what splits the rows", async () => {
    const { client, calls } = fakeApi({
      "GET /chat/data/summary": SUMMARY,
      "GET /chat/data/clients": { clients: [] },
      "POST /chat/data/imports?filename=keywords.csv": preview(),
      "PUT /chat/data/imports/imp1/mapping": () => preview(),
    });
    const user = userEvent.setup();
    render(<DataPage client={client} />);
    await user.upload(await screen.findByLabelText("Choose file…"), new File(["x"], "keywords.csv", { type: "text/csv" }));

    const levels = await screen.findByRole("region", { name: "Levels and breakdowns" });
    expect(within(levels).getByRole("heading", { name: "Level: Ad group × Keyword" })).toBeInTheDocument();
    expect(levels).toHaveTextContent("Its 5 rows are kept at that level");
    expect(within(levels).getByRole("row", { name: /Keyword/ })).toHaveTextContent("zest shoes, zest sale");

    await user.click(within(levels).getByRole("button", { name: "Keyword is not a breakdown" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ mapping: {}, not_breakdown_columns: ["Keyword"] }));
    await user.click(screen.getByRole("button", { name: "Split rows by Theme" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ mapping: {}, breakdown_columns: ["Theme"] }));
  });

  it("lists breakdowns apart from the figures in the Fields tab", async () => {
    const { client } = fakeApi({
      "GET /chat/data/summary": SUMMARY,
      "GET /chat/data/clients": { clients: [] },
      "GET /chat/data/fields": FIELDS,
    });
    const user = userEvent.setup();
    render(<DataPage client={client} />);
    await user.click(await screen.findByRole("tab", { name: "Fields" }));
    const levels = await screen.findByRole("region", { name: "Levels and breakdowns" });
    const device = within(levels).getByRole("row", { name: /Device/ });
    expect(device).toHaveTextContent("Mobile, Desktop, Tablet");
    expect(within(levels).getByRole("row", { name: /Keyword/ })).toHaveTextContent("Ad group × Keyword");
    expect(screen.getByText("1 field")).toBeInTheDocument(); // quality score only: breakdowns aren't figures
  });

  it("builds dashboard tiles by a breakdown, split per value and filtered to one", async () => {
    const dash = {
      dashboard_id: "d1", name: "Overview",
      filters: { range: { preset: "last_30_days" }, client_id: null }, tiles: [], updated_at: "2026-12-09T09:00:00Z",
    };
    const { client, calls } = fakeApi({
      "GET /chat/dashboards": { dashboards: [{ dashboard_id: "d1", name: "Overview", tiles: 0, updated_at: dash.updated_at }], can_edit: true },
      "GET /chat/dashboards/d1": dash,
      "GET /chat/data/clients": { clients: [] },
      "GET /chat/data/fields": FIELDS,
      "POST /chat/dashboards/d1/tiles": dash,
    });
    const user = userEvent.setup();
    render(<DashboardsPage client={client} />);
    await user.click(await screen.findByRole("button", { name: "Add tile" }));
    const lines = await screen.findByLabelText("Lines");
    await waitFor(() => expect(within(lines).getByRole("option", { name: "One per device" })).toBeInTheDocument());
    expect(within(lines).queryByRole("option", { name: "One per keyword" })).toBeNull(); // too many values to colour
    await user.selectOptions(lines, "device");
    await user.selectOptions(screen.getByLabelText("Only where"), "keyword");
    await user.type(screen.getByLabelText("is"), "zest shoes");
    await user.click(screen.getByRole("button", { name: "Add tile" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        kind: "line", metric: "spend", group: "auto", split_by: "device", filters: { keyword: "zest shoes" },
      }),
    );
  });

  it("colours a breakdown's lines by value and says which level the figures come from", () => {
    const line: ChartData = {
      kind: "line", title: "Clicks by day and device", metric: "clicks", metric_label: "Clicks", unit: "count", currency: "INR",
      date_from: "2026-11-01", date_to: "2026-11-02", range_label: null, scope: null, data_as_of: null, level: "Device",
      spec: { kind: "line", metric: "clicks", split_by: "device" }, grain: "day", x: ["2026-11-01", "2026-11-02"],
      series: [
        { key: "Mobile", name: "Mobile", values: [55, 50], slot: 1 },
        { key: "Tablet", name: "Tablet", values: [0, 22], slot: 3 },
        { key: "Fridge", name: "Fridge", values: [1, 0], slot: null },
      ],
    };
    render(<ChartCard data={line} />);
    expect(screen.getByText(/from device rows/)).toBeInTheDocument();
    const keys = within(screen.getByRole("list", { name: "Lines" })).getAllByRole("listitem").map((li) => li.querySelector("span")!.style.background);
    expect(keys).toEqual(["var(--aos-series-1)", "var(--aos-series-3)", "var(--aos-series-other)"]);
  });
});
