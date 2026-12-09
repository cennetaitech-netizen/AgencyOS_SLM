import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ConnectionsPanel } from "../src/components/ConnectionsPanel";
import { fakeApi } from "./fakeApi";

const platforms = [
  { platform: "google_ads", label: "Google Ads", configured: false, note: "Needs Google Ads app keys.", levels: [] },
  {
    platform: "sample",
    label: "Sample platform",
    configured: true,
    note: "",
    levels: [
      { key: "campaign", label: "Campaign", default: true },
      { key: "keyword", label: "Keyword", default: true },
      { key: "device", label: "Device", default: false },
    ],
  },
];
const conn = (over: Record<string, unknown>) => ({
  connection_id: "c1", platform: "sample", platform_label: "Sample platform", name: "Sample account",
  status: "setup", accounts: [], settings: { levels: ["campaign", "keyword"], history_days: 90 },
  last_sync_at: null, last_success_at: null, synced_through: null, last_error: null, sync_requested: false,
  created_at: "2026-12-01T00:00:00Z", last_run: null, ...over,
});

describe("Connections", () => {
  it("chooses accounts for a new connection, each with its client", async () => {
    let current = conn({});
    const { client, calls } = fakeApi({
      "GET /chat/connectors": () => ({ platforms, connections: [current], can_manage: true }),
      "GET /chat/connectors/c1/accounts": {
        accounts: [
          { id: "sample-101", name: "Sample Brand", currency: "INR", timezone: "Asia/Kolkata" },
          { id: "sample-202", name: "Sample Retail", currency: "INR", timezone: "Asia/Kolkata" },
        ],
      },
      "GET /chat/data/clients": { clients: [{ client_id: "cl_1", name: "Acme Foods" }] },
      "PATCH /chat/connectors/c1": (body: unknown) => {
        const b = body as { accounts: { id: string; client_name: string }[] };
        current = conn({ status: "active", accounts: b.accounts.map((a) => ({ ...a, name: "Sample Brand" })) });
        return current;
      },
    });
    const user = userEvent.setup();
    render(<ConnectionsPanel client={client} initialConnection="c1" />);

    expect(await screen.findByText("Needs setup")).toBeInTheDocument(); // Google Ads has no app keys here
    const setup = await screen.findByRole("region", { name: "Set up Sample platform" });
    await user.click(await within(setup).findByLabelText("Pull Sample Brand"));
    const clientBox = within(setup).getByLabelText("Client for Sample Brand");
    await user.clear(clientBox);
    expect(within(setup).getByRole("button", { name: "Save and start pulling" })).toBeDisabled();
    await user.type(clientBox, "Acme Foods");
    await user.click(within(setup).getByLabelText("Device"));
    await user.click(within(setup).getByRole("button", { name: "Save and start pulling" }));

    await waitFor(() => expect(screen.queryByRole("region", { name: "Set up Sample platform" })).toBeNull());
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      accounts: [{ id: "sample-101", client_name: "Acme Foods" }],
      levels: ["campaign", "keyword", "device"],
      history_days: 90,
    });
    expect(await screen.findByRole("row", { name: /Sample platform/ })).toHaveTextContent("Acme Foods");
  });

  it("shows a failed pull and asks to connect again when the sign-in expired", async () => {
    const { client } = fakeApi({
      "GET /chat/connectors": {
        platforms,
        connections: [
          conn({
            status: "reconnect",
            accounts: [{ id: "sample-101", name: "Sample Brand", client_name: "Acme Foods" }],
            last_error: "Sample no longer accepts this connection: connect it again.",
          }),
        ],
        can_manage: true,
      },
    });
    render(<ConnectionsPanel client={client} connectionError="This connection attempt has expired." />);
    const row = await screen.findByRole("row", { name: /Sample platform/ });
    expect(row).toHaveTextContent("connect it again");
    expect(within(row).getByRole("button", { name: "Connect again" })).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Pull now" })).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("expired");
  });

  it("tells members who can't manage connections who can", async () => {
    const { client } = fakeApi({ "GET /chat/connectors": { platforms, connections: [], can_manage: false } });
    render(<ConnectionsPanel client={client} />);
    expect(await screen.findByText(/Planners and admins/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect" })).toBeNull();
  });
});
