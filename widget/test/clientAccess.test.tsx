import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { TeamPage } from "../src/components/accounts/TeamPage";
import { fakeApi } from "./fakeApi";

const person = (over: Record<string, unknown>) => ({
  email: "x@acme.test", status: "active", request_note: null, requested_at: null, last_login_at: null,
  sign_in: ["password"], disabled: false, can_reset_password: false, client_ids: null, ...over,
});

describe("Team page: which clients someone sees", () => {
  it("limits a member to some clients and gives an admin every client", async () => {
    let kaiClients: string[] | null = null;
    const { client, calls } = fakeApi({
      "GET /chat/team/members": () => ({
        roles: { member: "Member", planner: "Planner", org_admin: "Admin" },
        members: [
          person({ user_id: "u1", name: "Ana", role: "org_admin" }),
          person({ user_id: "u2", name: "Kai", role: "planner", client_ids: kaiClients }),
        ],
      }),
      "GET /chat/data/clients": {
        clients: [
          { client_id: "cl_acme", name: "Acme Foods" },
          { client_id: "cl_nova", name: "Nova Fitness" },
        ],
      },
      "PUT /chat/team/members/u2/clients": (body: unknown) => {
        kaiClients = (body as { client_ids: string[] | null }).client_ids;
        return { user_id: "u2", client_ids: kaiClients };
      },
    });
    const user = userEvent.setup();
    render(<TeamPage client={client} />);
    const people = await screen.findByRole("table", { name: /People/ });
    expect(within(people).getByRole("row", { name: /Ana/ })).toHaveTextContent("Every client");
    expect(within(people).queryByRole("button", { name: "Change which clients Ana sees" })).toBeNull(); // admins see all

    await user.click(await screen.findByRole("button", { name: "Change which clients Kai sees" }));
    const picker = screen.getByRole("group", { name: "Which clients Kai sees" });
    await user.click(within(picker).getByLabelText("Only these (view only)"));
    const save = within(picker).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled(); // at least one client
    await user.click(within(picker).getByLabelText("Acme Foods"));
    await user.click(save);
    await waitFor(() => expect(within(people).getByRole("row", { name: /Kai/ })).toHaveTextContent("Acme Foods"));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ client_ids: ["cl_acme"] });

    await user.click(screen.getByRole("button", { name: "Change which clients Kai sees" }));
    await user.click(screen.getByLabelText("Every client"));
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ client_ids: null }));
  });
});
