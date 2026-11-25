import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { DataPage } from "../src/components/DataPage";
import type { ImportPreview } from "../src/types";
import { fakeApi } from "./fakeApi";

const PLATFORMS = [
  { id: "google_ads", label: "Google Ads" },
  { id: "meta", label: "Meta" },
];
const SUMMARY = {
  clients: 1, campaigns: 0, daily_rows: 0, date_from: null, date_to: null, updated_at: null, total_spend: 0,
  can_edit: true, can_delete: true, assistant_reads_this_data: true, platforms: PLATFORMS,
  fields: ["date", "client", "campaign", "campaign_id", "platform", "spend", "impressions", "clicks", "conversions", "revenue"],
  max_upload_bytes: 10_000_000,
};
const MAPPING = {
  date: "Day", client: null, campaign: "Campaign", campaign_id: null, platform: null, spend: null,
  impressions: "Impr.", clicks: null, conversions: null, revenue: null,
};

const preview = (over: Partial<ImportPreview> = {}): ImportPreview => ({
  import_id: "imp1", filename: "google.csv", status: "preview", header: ["Day", "Campaign", "Cost", "Impr."],
  mapping: MAPPING as ImportPreview["mapping"], unmapped_columns: ["Cost"], missing_required: ["spend"],
  blocking: "Choose the file's column for spend (or cost) below (or add it to the file).", needs: ["client", "platform"],
  rows_in_file: 3, rows_ok: 0, rows_rejected: 0, rows_skipped: 0, daily_rows: 0, rows_combined: 0,
  date_from: null, date_to: null, totals: { spend: 0, impressions: 0, clicks: 0, conversions: 0, revenue: 0 },
  campaigns: [], errors: [], errors_total: 0, warnings: [], sample: [], ...over,
});

describe("DataPage import", () => {
  it("uploads, fixes an unmatched column, fills in the client and platform, and imports", async () => {
    const ready = preview({
      mapping: { ...MAPPING, spend: "Cost" } as ImportPreview["mapping"], unmapped_columns: [], missing_required: [],
      blocking: null, rows_ok: 2, rows_rejected: 1, daily_rows: 2, date_from: "2026-11-01", date_to: "2026-11-02",
      totals: { spend: 1500.5, impressions: 3000, clicks: 0, conversions: 0, revenue: 0 },
      campaigns: [{ client: null, campaign: "Diwali Search", platform: null, days: 2, spend: 1500.5, new: true }],
      errors: [{ row: 4, column: "Cost", value: "abc", problem: "not a number: 'abc'" }], errors_total: 1,
    });
    let uploaded: unknown;
    const { client, calls } = fakeApi({
      "GET /chat/data/summary": SUMMARY,
      "GET /chat/data/clients": { clients: [{ client_id: "cl_acme", name: "Acme Foods", campaigns: 0 }] },
      "POST /chat/data/imports?filename=google.csv": (body: unknown) => {
        uploaded = body;
        return preview();
      },
      "PUT /chat/data/imports/imp1/mapping": ready,
      "POST /chat/data/imports/imp1/commit": {
        ...ready, status: "imported",
        imported: { daily_rows: 2, new_clients: 0, new_campaigns: 1, rows_rejected: 1, client_name: "Acme Foods", platform: "google_ads" },
      },
    });
    const user = userEvent.setup();
    render(<DataPage client={client} />);

    const file = new File(["Day,Campaign,Cost,Impr.\n"], "google.csv", { type: "text/csv" });
    await user.upload(await screen.findByLabelText("Choose file…"), file);
    expect(uploaded).toBe(file); // sent as the raw body, not JSON

    expect(await screen.findByRole("alert")).toHaveTextContent("column for spend");
    const importBtn = screen.getByRole("button", { name: /^Import/ });
    expect(importBtn).toBeDisabled();

    await user.selectOptions(screen.getByLabelText("Column for Spend"), "Cost");
    await waitFor(() => expect(screen.queryByText(/column for spend/)).not.toBeInTheDocument());
    expect(calls.find((c) => c.path.endsWith("/mapping"))?.body).toEqual({ mapping: { spend: "Cost" } });
    expect(screen.getByText("not a number: 'abc'")).toBeInTheDocument();
    const campaignRow = screen.getByText("Diwali Search").closest("tr")!;
    expect(within(campaignRow).getByText("New")).toBeInTheDocument();

    // Still blocked until the client and platform are given.
    expect(screen.getByRole("button", { name: "Import 2 rows" })).toBeDisabled();
    await user.type(screen.getByLabelText("Which client these campaigns belong to"), "Acme Foods");
    await user.selectOptions(screen.getByLabelText("Which platform they ran on"), "google_ads");
    await user.click(screen.getByRole("button", { name: "Import 2 rows" }));

    expect(await screen.findByText(/Saved 2 days of results, with 1 new campaign/)).toBeInTheDocument();
    expect(screen.getByText(/1 row was skipped/)).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/commit"))?.body).toEqual({ client_name: "Acme Foods", platform: "google_ads" });
  });

  it("offers sample data when the organisation has none, and hides editing from members", async () => {
    const { client, calls } = fakeApi({
      "GET /chat/data/summary": { ...SUMMARY, clients: 0 },
      "GET /chat/data/clients": { clients: [] },
      "POST /chat/data/sample": { clients: 2, campaigns: 4, daily_rows: 180 },
    });
    render(<DataPage client={client} />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Load sample data" }));
    expect(await screen.findByText(/Loaded sample data: 2 clients, 4 campaigns, 180 days/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path === "/chat/data/sample")).toBe(true);
  });

  it("members can read but not import or edit", async () => {
    const { client } = fakeApi({
      "GET /chat/data/summary": { ...SUMMARY, can_edit: false, can_delete: false, campaigns: 1 },
      "GET /chat/data/clients": { clients: [{ client_id: "cl_acme", name: "Acme Foods", campaigns: 1 }] },
      "GET /chat/data/campaigns": {
        campaigns: [{ campaign_id: "c1", client_id: "cl_acme", name: "Diwali Search", platform: "google_ads", status: "active", budget: 300000, flight_start: null, flight_end: null }],
      },
    });
    render(<DataPage client={client} />);
    expect(await screen.findByText(/can view this data but not import/)).toBeInTheDocument();
    // One of each reads "1 client", "1 campaign", not "1 clients".
    expect(screen.getByLabelText("Data summary")).toHaveTextContent(/^1 client\s*1 campaign\s*0 days of results$/);
    await userEvent.setup().click(screen.getByRole("tab", { name: "Clients & campaigns" }));
    expect(await screen.findByText("Diwali Search")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add campaign" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete all data" })).toBeNull();
  });
});
