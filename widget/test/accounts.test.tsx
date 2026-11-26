import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChangePassword, RequestAccess, SignIn } from "../src/components/accounts/SignIn";
import { TeamPage } from "../src/components/accounts/TeamPage";
import type { AccountMe } from "../src/types";
import { fakeApi, json } from "./fakeApi";

const PLATFORM = { providers: [{ connection: "google", label: "Continue with Google" }], password: true, agency_sso: null };

describe("SignIn", () => {
  it("sends people on an agency's domain to its SSO, and still lets admin-made password users in", async () => {
    const { client, calls } = fakeApi({
      "GET /auth/options": PLATFORM,
      "GET /auth/options?email=ravi%40acme.test": {
        ...PLATFORM,
        password: false,
        agency_sso: { connection: "org:o1", label: "Continue with Acme Media SSO" },
      },
      "POST /auth/login": { must_change_password: true },
    });
    const navigate = vi.fn();
    const onSignedIn = vi.fn();
    const user = userEvent.setup();
    render(<SignIn client={client} navigate={navigate} onSignedIn={onSignedIn} initialError="This sign-in link has expired." />);
    expect(screen.getByRole("alert")).toHaveTextContent("expired");
    expect(await screen.findByRole("button", { name: "Continue with Google" })).toBeInTheDocument();

    await user.type(screen.getByLabelText("Work email"), "ravi@acme.test");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.click(await screen.findByRole("button", { name: "Continue with Acme Media SSO" }));
    expect(navigate).toHaveBeenCalledWith("http://api/auth/sso/start?connection=org%3Ao1&return_to=%2F&login_hint=ravi%40acme.test");
    expect(screen.queryByLabelText("Password")).toBeNull(); // SSO is required for this domain...

    await user.click(screen.getByRole("button", { name: "I have a password from my admin" })); // ...unless the admin gave one
    await user.type(screen.getByLabelText("Password"), "first-password-1");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(onSignedIn).toHaveBeenCalled());
    expect(calls.find((c) => c.path === "/auth/login")?.body).toEqual({ email: "ravi@acme.test", password: "first-password-1" });
  });

  it("shows why a password sign-in failed", async () => {
    const { client } = fakeApi({
      "GET /auth/options": PLATFORM,
      "GET /auth/options?email=p%40x.test": PLATFORM,
      "POST /auth/login": () => json({ detail: { code: "wrong_password", message: "The email or password is wrong." } }, 401),
    });
    const user = userEvent.setup();
    render(<SignIn client={client} onSignedIn={vi.fn()} />);
    await user.type(screen.getByLabelText("Work email"), "p@x.test");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.type(await screen.findByLabelText("Password"), "nope");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The email or password is wrong.");
  });
});

describe("ChangePassword and RequestAccess", () => {
  it("makes the person choose their own password", async () => {
    const { client, calls } = fakeApi({ "POST /auth/password": { changed: true } });
    const onDone = vi.fn();
    const user = userEvent.setup();
    render(<ChangePassword client={client} forced onDone={onDone} />);
    await user.type(screen.getByLabelText("New password"), "violet-harbour-71-lamp");
    await user.type(screen.getByLabelText("New password again"), "violet-harbour-71-lamX");
    await user.click(screen.getByRole("button", { name: "Save password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("don't match");
    await user.clear(screen.getByLabelText("New password again"));
    await user.type(screen.getByLabelText("New password again"), "violet-harbour-71-lamp");
    await user.click(screen.getByRole("button", { name: "Save password" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(calls[0].body).toEqual({ new: "violet-harbour-71-lamp", current: null });
  });

  it("asks to join by code or by email domain, and shows requests waiting", async () => {
    const me: AccountMe = {
      user: { user_id: "u1", email: "ravi@acme.test", name: "Ravi", is_staff: false, must_change_password: false, has_password: false },
      sso: true,
      memberships: [{ org_id: "o2", name: "Nova Digital", role: "member", status: "pending", requested_at: null, decided_at: null }],
      suggested: [{ org_id: "o1", name: "Acme Media" }],
      agencies: null,
    };
    const { client, calls } = fakeApi({
      "POST /auth/requests": (body: unknown) => ({ org_id: "o1", name: "Acme Media", status: "pending", ...(body as object) }),
      "DELETE /auth/requests/o2": () => json(null, 204),
    });
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<RequestAccess client={client} me={me} onChange={onChange} />);
    expect(within(screen.getByRole("list", { name: "Your requests" })).getByText(/Waiting for an admin/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Note for the admin (optional)"), "Zest buyer");
    await user.click(screen.getByRole("button", { name: "Ask to join Acme Media" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Asked to join Acme Media");
    expect(calls.find((c) => c.path === "/auth/requests")?.body).toEqual({ org_id: "o1", note: "Zest buyer" });

    await user.type(screen.getByLabelText("Agency join code"), "K7QM-4TZP");
    await user.click(screen.getByRole("button", { name: "Ask to join" }));
    await waitFor(() => expect(calls.filter((c) => c.path === "/auth/requests").at(-1)?.body).toEqual({ join_code: "K7QM-4TZP" }));

    await user.click(screen.getByRole("button", { name: "Withdraw" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });
});

const MEMBERS = {
  roles: { member: "Member", planner: "Planner", org_admin: "Admin" },
  members: [
    { user_id: "u9", email: "sam@group.test", name: "Sam", role: "member", status: "pending", request_note: "Zest buyer", requested_at: "2026-11-26T09:00:00Z", last_login_at: null, sign_in: ["sso"], disabled: false, can_reset_password: false },
    { user_id: "u1", email: "ana@acme.test", name: "Ana", role: "org_admin", status: "active", request_note: null, requested_at: null, last_login_at: "2026-11-26T09:00:00Z", sign_in: ["password"], disabled: false, can_reset_password: false },
  ],
};

describe("TeamPage", () => {
  it("approves a request with a role and adds someone with a first password", async () => {
    const { client, calls } = fakeApi({
      "GET /chat/team/members": MEMBERS,
      "POST /chat/team/members/u9/approve": { status: "active" },
      "POST /chat/team/members": { user_id: "u5", email: "neha@acme.test", role: "planner", temporary_password: "Tmp-pass-123456" },
    });
    const user = userEvent.setup();
    render(<TeamPage client={client} />);
    const requests = await screen.findByRole("table", { name: "Access requests" });
    expect(within(requests).getByText("Zest buyer")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Role for Sam"), "planner");
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.find((c) => c.path.endsWith("/approve"))?.body).toEqual({ role: "planner" }));

    const add = screen.getByRole("form", { name: "Add a person" });
    await user.type(within(add).getByLabelText("Email"), "neha@acme.test");
    await user.selectOptions(within(add).getByLabelText("Role"), "planner");
    await user.selectOptions(within(add).getByLabelText("Signs in with"), "password");
    await user.click(within(add).getByRole("button", { name: "Add" }));
    expect(await screen.findByText("Tmp-pass-123456")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.path === "/chat/team/members")?.body).toEqual({
      email: "neha@acme.test",
      name: "",
      role: "planner",
      generate_password: true,
    });
  });

  it("saves SSO settings, and needs a verified domain before requiring SSO", async () => {
    const account = {
      org_id: "o1",
      name: "Acme Media",
      join_code: "K7QM4TZP",
      status: "active",
      domains: [{ domain: "acme.test", verified: false }],
      sso: null,
      redirect_uri: "https://assistant.test/auth/sso/callback",
      platform: { google: false, microsoft: false },
    };
    const { client, calls } = fakeApi({
      "GET /chat/team/members": MEMBERS,
      "GET /chat/team/account": account,
      "PUT /chat/team/account/sso": (body: unknown) => ({ ...(body as object), has_secret: true }),
    });
    const user = userEvent.setup();
    render(<TeamPage client={client} />);
    await user.click(await screen.findByRole("tab", { name: "Sign-in settings" }));
    expect(await screen.findByText("K7QM4TZP")).toBeInTheDocument();
    expect(screen.getByText("https://assistant.test/auth/sso/callback")).toBeInTheDocument();
    expect(screen.getByLabelText(/Require SSO for/)).toBeDisabled();
    expect(screen.getByRole("option", { name: "SAML (coming soon)" })).toBeDisabled();

    await user.type(screen.getByLabelText("Issuer URL"), "https://acme.okta.com");
    await user.type(screen.getByLabelText("Client ID"), "cid");
    await user.type(screen.getByLabelText("Client secret"), "sec");
    await user.click(screen.getByRole("button", { name: "Save SSO" }));
    expect(await screen.findByRole("status")).toHaveTextContent("SSO settings saved.");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      provider: "oidc",
      issuer: "https://acme.okta.com",
      client_id: "cid",
      client_secret: "sec",
      tenant_id: "",
      enforce: false,
      enabled: true,
    });
  });
});
