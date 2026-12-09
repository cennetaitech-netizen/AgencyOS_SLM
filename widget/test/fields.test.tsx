import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ChartCard } from "../src/components/charts/Chart";
import { DashboardsPage } from "../src/components/DashboardsPage";
import { DataPage } from "../src/components/DataPage";
import type { CatalogueField, ChartData, ImportPreview } from "../src/types";
import { fakeApi } from "./fakeApi";

const SUMMARY = {
  clients: 1, campaigns: 2, daily_rows: 4, date_from: "2026-11-01", date_to: "2026-11-02", updated_at: null, total_spend: 5200,
  can_edit: true, can_delete: true, assistant_reads_this_data: true, platforms: [{ id: "google_ads", label: "Google Ads" }],
  fields: ["date", "client", "campaign", "campaign_id", "platform", "spend", "impressions", "clicks", "conversions", "revenue"],
  max_upload_bytes: 10_000_000,
};

const SHARE: CatalogueField = {
  key: "search_impr_share", label: "Search impr. share", unit: "percent", aggregation: "weighted_avg", weight: "impressions",
  how: "average weighted by impressions", platforms: ["google_ads"], aliases: ["Search impr. share", "Search impression share"],
  description: null, hidden: false, core: false, updated_at: "2026-11-26T10:00:00Z",
};
const REACH: CatalogueField = {
  ...SHARE, key: "reach", label: "Reach", unit: "count", aggregation: "none", weight: null,
  how: "can't be added up across days or campaigns", aliases: ["Reach"],
};
const TYPE: CatalogueField = { ...SHARE, key: "campaign_type", label: "Campaign type", unit: "text", aggregation: "last", weight: null, how: "latest value", aliases: ["Campaign type"] };
const FIELDS = {
  core: [{ key: "spend", label: "Spend", unit: "money", how: "added up", core: true }],
  fields: [REACH, SHARE, TYPE],
  can_edit: true,
};

const preview = (over: Partial<ImportPreview> = {}): ImportPreview => ({
  import_id: "imp1", filename: "google.csv", status: "preview",
  header: ["Day", "Campaign", "Cost", "Search impr. share", "Reach", "Phone calls"],
  mapping: { date: "Day", client: null, campaign: "Campaign", campaign_id: null, platform: null, spend: "Cost", impressions: null, clicks: null, conversions: null, revenue: null },
  unmapped_columns: [], missing_required: [], blocking: null, needs: [],
  rows_in_file: 4, rows_ok: 4, rows_rejected: 0, rows_skipped: 0, daily_rows: 4, rows_combined: 0,
  date_from: "2026-11-01", date_to: "2026-11-02", totals: { spend: 5200, impressions: 0, clicks: 0, conversions: 0, revenue: 0 },
  campaigns: [], errors: [], errors_total: 0, warnings: [], sample: [],
  extra_fields: [
    { column: "Search impr. share", key: "search_impr_share", label: "Search impr. share", unit: "percent", aggregation: "weighted_avg", weight: "impressions", how: "average weighted by impressions", filled: 2, new: false },
    { column: "Phone calls", key: "phone_calls", label: "Phone calls", unit: "count", aggregation: "sum", weight: null, how: "added up", filled: 4, new: true },
  ],
  skipped_columns: [],
  ...over,
});

describe("every imported column", () => {
  it("lists the extra columns in the preview and lets the user not keep one", async () => {
    const skipped = preview({ extra_fields: preview().extra_fields!.slice(0, 1), unmapped_columns: ["Phone calls"], skipped_columns: ["Phone calls"] });
    const { client, calls } = fakeApi({
      "GET /chat/data/summary": SUMMARY,
      "GET /chat/data/clients": { clients: [] },
      "POST /chat/data/imports?filename=google.csv": preview(),
      "PUT /chat/data/imports/imp1/mapping": (body: unknown) => ((body as { keep_columns?: string[] }).keep_columns ? preview() : skipped),
    });
    const user = userEvent.setup();
    render(<DataPage client={client} />);
    await user.upload(await screen.findByLabelText("Choose file…"), new File(["x"], "google.csv", { type: "text/csv" }));

    expect(await screen.findByText(/Also keeping 2 other columns/)).toBeInTheDocument();
    const row = screen.getByRole("row", { name: /Phone calls/ });
    expect(within(row).getByText("New")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Search impr. share/ })).toHaveTextContent("average weighted by impressions");

    await user.click(screen.getByRole("button", { name: "Don't keep Phone calls" }));
    expect(await screen.findByText(/Not kept:/)).toHaveTextContent("Phone calls");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ mapping: {}, skip_columns: ["Phone calls"] });

    await user.click(screen.getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ mapping: {}, keep_columns: ["Phone calls"] }));
  });

  it("shows the field list, finds a field and lets an editor correct one", async () => {
    const { client, calls } = fakeApi({
      "GET /chat/data/summary": SUMMARY,
      "GET /chat/data/clients": { clients: [] },
      "GET /chat/data/fields": FIELDS,
      "PATCH /chat/data/fields/reach": (body: unknown) => ({ ...REACH, ...(body as object), how: "plain average" }),
    });
    const user = userEvent.setup();
    render(<DataPage client={client} />);
    await user.click(await screen.findByRole("tab", { name: "Fields" }));
    expect(await screen.findByText("3 fields")).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /Search impr. share/ })).toHaveTextContent("Google Ads"); // the name, not google_ads
    await user.type(screen.getByLabelText("Find a field"), "impression share");
    expect(screen.getByText("1 field of 3")).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /Reach/ })).toBeNull();
    await user.clear(screen.getByLabelText("Find a field"));

    await user.click(screen.getByRole("button", { name: "Edit Reach" }));
    const form = screen.getByRole("form", { name: "Edit Reach" });
    // A number field can't become text.
    expect(within(form).queryByRole("option", { name: "Text" })).toBeNull();
    await user.selectOptions(within(form).getByLabelText("Across days and campaigns"), "avg");
    await user.type(within(form).getByLabelText("Description (optional)"), "Unique people");
    await user.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByRole("row", { name: /Reach/ })).toHaveTextContent("plain average"));
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      label: "Reach",
      unit: "count",
      aggregation: "avg",
      weight: null,
      description: "Unique people",
      hidden: false,
    });

    // A text field only offers "latest value" or "can't be added up".
    await user.click(screen.getByRole("button", { name: "Edit Campaign type" }));
    const textForm = screen.getByRole("form", { name: "Edit Campaign type" });
    expect(within(within(textForm).getByLabelText("Across days and campaigns")).getAllByRole("option")).toHaveLength(2);
  });

  it("offers extra fields as dashboard measures and table columns, and shows them in tables", async () => {
    const dash = {
      dashboard_id: "d1", name: "Overview",
      filters: { range: { preset: "last_30_days" }, client_id: null }, tiles: [], updated_at: "2026-11-26T09:00:00Z",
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
    const measure = await screen.findByLabelText("Measure");
    await waitFor(() => expect(within(measure).getByRole("option", { name: "Search impr. share" })).toBeInTheDocument());
    expect(within(measure).queryByRole("option", { name: "Campaign type" })).toBeNull(); // text can't be charted
    await user.selectOptions(measure, "search_impr_share");
    await user.click(screen.getByRole("button", { name: "Add tile" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ kind: "line", metric: "search_impr_share", group: "auto" }));

    const table: ChartData = {
      kind: "table", title: "Results by campaign", metric: "spend", metric_label: "Spend", unit: "money", currency: "INR",
      date_from: "2026-11-01", date_to: "2026-11-02", range_label: null, scope: null, data_as_of: null,
      spec: { kind: "table", group: "campaign", fields: ["search_impr_share", "reach"] },
      columns: ["spend", "search_impr_share", "reach"],
      column_labels: { search_impr_share: "Search impr. share", reach: "Reach" },
      column_units: { search_impr_share: "percent", reach: "count" },
      rows: [{ key: "c1", name: "Brand", spend: 4000, search_impr_share: 56.375, reach: null }],
      totals: { spend: 4000, search_impr_share: 56.375, reach: null },
    };
    render(<ChartCard data={table} />);
    const grid = screen.getAllByRole("table").at(-1)!;
    expect(within(grid).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Campaign", "Spend", "Search impr. share", "Reach"]);
    expect(within(grid).getByRole("row", { name: /Brand/ })).toHaveTextContent("₹4,000.0056.38%–");
  });
});
