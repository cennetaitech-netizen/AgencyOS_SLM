import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { AssistantPanel } from "../src/components/AssistantPanel";
import { ChartCard } from "../src/components/charts/Chart";
import { DashboardsPage } from "../src/components/DashboardsPage";
import type { ChartData, Dashboard } from "../src/types";
import { WALLET, fakeApi, sseResponse } from "./fakeApi";

const base = {
  date_from: "2026-11-01",
  date_to: "2026-11-03",
  range_label: null,
  scope: null,
  data_as_of: "2026-11-23T18:16:55Z",
  currency: "INR",
};

const LINE: ChartData = {
  ...base,
  kind: "line",
  title: "Spend by day and platform",
  metric: "spend",
  metric_label: "Spend",
  unit: "money",
  spec: { kind: "line", metric: "spend", group: "auto", split_by: "platform" },
  grain: "day",
  x: ["2026-11-01", "2026-11-02", "2026-11-03"],
  series: [
    { key: "google_ads", name: "Google Ads", values: [1000, 0, 312345.5] },
    { key: "meta", name: "Meta", values: [500, 900, 0] },
  ],
};

const NUMBER = (over: Partial<ChartData> = {}): ChartData => ({
  ...base,
  kind: "number",
  title: "CPA",
  metric: "cpa",
  metric_label: "CPA",
  unit: "money",
  spec: { kind: "number", metric: "cpa" },
  value: 110,
  previous: 100,
  previous_from: "2026-10-29",
  previous_to: "2026-10-31",
  change_pct: 10,
  up_is_good: false,
  ...over,
});

describe("charts", () => {
  it("draws one line per platform with a legend, reads values by keyboard, and has a table view", async () => {
    render(<ChartCard data={LINE} />);
    expect(screen.getByText("Spend by day and platform")).toBeInTheDocument();
    expect(screen.getByText("1 Nov – 3 Nov 2026")).toBeInTheDocument();
    const legend = screen.getByRole("list", { name: "Lines" });
    expect(within(legend).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Google Ads", "Meta"]);

    const plot = screen.getByRole("img");
    plot.focus();
    fireEvent.keyDown(plot, { key: "End" });
    const tip = screen.getByRole("status");
    expect(tip).toHaveTextContent("3 Nov 2026");
    expect(tip).toHaveTextContent("₹3,12,345.50"); // Indian digit grouping for rupees
    expect(tip).toHaveTextContent("Meta");

    await userEvent.setup().click(screen.getByRole("button", { name: "Show table" }));
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["Date", "Google Ads", "Meta"]);
    expect(within(table).getByRole("row", { name: /2 Nov 2026/ })).toHaveTextContent("₹0.00₹900.00");
  });

  it("shows bars biggest first with the rest as Other, and a number with its change", () => {
    const bars: ChartData = {
      ...base,
      kind: "bar",
      title: "ROAS by campaign",
      metric: "roas",
      metric_label: "ROAS",
      unit: "ratio",
      spec: { kind: "bar", metric: "roas", group: "campaign" },
      bars: [
        { key: "a", name: "Diwali Search", value: 4.25 },
        { key: "__other__", name: "Other (3)", value: 1.5, other: true },
      ],
    };
    const { rerender } = render(<ChartCard data={bars} />);
    expect(screen.getByRole("listitem", { name: "Diwali Search: 4.25×" })).toBeInTheDocument();
    expect(screen.getByText("Other (3)")).toBeInTheDocument();

    // A campaign with no value (impression share on PMax) gets no bar at all.
    rerender(<ChartCard data={{ ...bars, bars: [bars.bars![0], { key: "pmax", name: "PMax", value: null }] }} />);
    const empty = screen.getByRole("listitem", { name: "PMax: no value" });
    expect(empty.querySelector(".aos-bars__bar")).toBeNull();
    expect(screen.getByRole("listitem", { name: "Diwali Search: 4.25×" }).querySelector(".aos-bars__bar")).not.toBeNull();

    rerender(<ChartCard data={NUMBER()} />);
    expect(screen.getByText("₹110.00")).toBeInTheDocument();
    const delta = screen.getByText(/Up 10% on the 3 days before/);
    expect(delta).toHaveClass("aos-stat__delta--bad"); // a higher CPA is worse
    rerender(<ChartCard data={NUMBER({ note: "No results are stored for this date range.", value: 0 })} />);
    expect(screen.getByText("No results are stored for this date range.")).toBeInTheDocument();
  });
});

const DASH: Dashboard = {
  dashboard_id: "d1",
  name: "Overview",
  filters: { range: { preset: "last_30_days", date_from: null, date_to: null }, client_id: null },
  tiles: [
    { id: "t1", kind: "number", metric: "cpa" },
    { id: "t2", kind: "line", metric: "spend", split_by: "platform" },
  ],
  updated_at: "2026-11-26T09:00:00Z",
};

describe("DashboardsPage", () => {
  it("creates the starter dashboard, runs every tile with the filters, and saves new defaults", async () => {
    let created = false;
    const { client, calls } = fakeApi({
      "GET /chat/dashboards": () => ({
        dashboards: created ? [{ dashboard_id: "d1", name: "Overview", tiles: 2, updated_at: DASH.updated_at }] : [],
        can_edit: true,
      }),
      "POST /chat/dashboards": () => {
        created = true;
        return DASH;
      },
      "GET /chat/dashboards/d1": DASH,
      "GET /chat/data/clients": { clients: [{ client_id: "cl_acme", name: "Acme Foods" }] },
      "POST /chat/data/query": (body: unknown) => ((body as { chart: { kind: string } }).chart.kind === "number" ? NUMBER() : LINE),
      "PATCH /chat/dashboards/d1": (body: unknown) => ({ ...DASH, ...(body as object) }),
    });
    const user = userEvent.setup();
    render(<DashboardsPage client={client} />);

    await user.click(await screen.findByRole("button", { name: "Create the starter dashboard" }));
    expect(calls.find((c) => c.method === "POST" && c.path === "/chat/dashboards")?.body).toEqual({ name: "Overview", starter: true });
    expect(await screen.findByText("Spend by day and platform")).toBeInTheDocument();
    expect(screen.getByText("₹110.00")).toBeInTheDocument();
    const queries = () => calls.filter((c) => c.path === "/chat/data/query").map((c) => c.body);
    expect(queries()).toContainEqual({
      chart: { kind: "line", metric: "spend", split_by: "platform" },
      range: { preset: "last_30_days", date_from: null, date_to: null },
      client_id: null,
    });
    expect(screen.queryByRole("button", { name: /Save as this dashboard's default/ })).toBeNull();

    // One filter row scopes every tile.
    await user.selectOptions(screen.getByLabelText("Dates"), "last_7_days");
    await user.selectOptions(screen.getByLabelText("Client"), "cl_acme");
    await waitFor(() =>
      expect(queries().filter((q) => JSON.stringify(q).includes("last_7_days") && JSON.stringify(q).includes("cl_acme"))).toHaveLength(2),
    );
    await user.click(screen.getByRole("button", { name: "Save as this dashboard's default" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
        filters: { range: { preset: "last_7_days" }, client_id: "cl_acme" },
      }),
    );

    // Tiles can be reordered.
    await user.click(screen.getByRole("button", { name: "Move tile 1 later" }));
    await waitFor(() =>
      expect((calls.filter((c) => c.method === "PATCH").at(-1)?.body as { tiles: { id: string }[] }).tiles.map((t) => t.id)).toEqual(["t2", "t1"]),
    );
  });

  it("members see dashboards but no editing controls", async () => {
    const { client } = fakeApi({
      "GET /chat/dashboards": { dashboards: [{ dashboard_id: "d1", name: "Overview", tiles: 2, updated_at: DASH.updated_at }], can_edit: false },
      "GET /chat/dashboards/d1": DASH,
      "GET /chat/data/clients": { clients: [] },
      "POST /chat/data/query": () => NUMBER(),
    });
    render(<DashboardsPage client={client} />);
    expect((await screen.findAllByText("₹110.00")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Add tile" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New dashboard" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Move tile/ })).toBeNull();
  });
});

describe("charts in chat", () => {
  it("shows the chart the assistant drew and adds it to a dashboard", async () => {
    const { client, calls } = fakeApi({
      "GET /chat/conversations": { conversations: [] },
      "GET /chat/wallet": WALLET,
      "POST /chat/conversations": { id: "conv-1" },
      "POST /chat/conversations/conv-1/messages": () =>
        sseResponse([
          ["message.start", { message_id: "msg-1", conversation_id: "conv-1" }],
          ["tool.start", { tool: "show_chart", label: "Drawing a chart" }],
          ["tool.end", { tool: "show_chart", ok: true }],
          ["chart", LINE],
          ["token", { text: "Google Ads spend peaked on 3 November." }],
          ["message.end", { message_id: "msg-1", billable_input_tokens: 5, billable_output_tokens: 9, tokens_charged: 14, billing_mode: "live", balance_after: 1, low_balance: false, alerts: [], quality_flags: {} }],
        ]),
      "GET /chat/dashboards": { dashboards: [{ dashboard_id: "d1", name: "Overview", tiles: 9, updated_at: DASH.updated_at }], can_edit: true },
      "POST /chat/dashboards/d1/tiles": DASH,
    });
    const user = userEvent.setup();
    render(<AssistantPanel client={client} />);
    await user.type(screen.getByLabelText("Message the assistant"), "chart spend by platform{Enter}");

    const log = screen.getByRole("log");
    expect(await within(log).findByText("Spend by day and platform")).toBeInTheDocument();
    expect(log).toHaveTextContent("Google Ads spend peaked on 3 November.");

    await user.click(within(log).getByRole("button", { name: "Add to dashboard" }));
    await user.click(await within(log).findByRole("button", { name: "Add" }));
    expect(await within(log).findByText(/Added to “Overview”/)).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/chat/dashboards/d1/tiles")?.body).toEqual({
      ...LINE.spec,
      title: "Spend by day and platform",
    });
  });
});
