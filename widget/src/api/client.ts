/**
 * Thin client for the AgencyOS Assistant API. The host app supplies auth via `getHeaders`
 * (e.g. `{ Authorization: "Bearer <token>" }`); in local dev the demo uses the X-Dev-* headers.
 */
import { readSSE } from "./sse";
import type {
  ActionCatalogItem,
  ActionProposal,
  ActionRules,
  BillingProfile,
  OrgSettings,
  Plan,
  ActionView,
  Cap,
  CheckoutResult,
  Conversation,
  Invoice,
  Pack,
  PackOrder,
  StoredMessage,
  StreamEvent,
  Subscription,
  Wallet,
  DailyMetrics,
  DailyResult,
  DataCampaign,
  DataClient,
  DataField,
  DataSummary,
  ImportHistoryItem,
  ImportPreview,
  Breakdown,
  CatalogueField,
  Connection,
  ConnectionAccount,
  ConnectionChanges,
  ConnectorPlatform,
  SyncRun,
  CoreField,
  FieldChanges,
  ChartData,
  ChartSpec,
  Dashboard,
  DashboardFilters,
  DashboardSummary,
  RangeSpec,
  Tile,
  AccountMe,
  AgencySummary,
  MemberRole,
  SignInOptions,
  TeamAccount,
  TeamMember,
} from "../types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
  ) {
    super(typeof detail === "string" ? detail : (detail as { message?: string })?.message ?? `HTTP ${status}`);
  }
}

export interface ClientOptions {
  baseUrl: string;
  getHeaders?: () => Record<string, string> | Promise<Record<string, string>>;
  fetch?: typeof fetch;
}

export class ChatApiClient {
  private baseUrl: string;
  private getHeaders: NonNullable<ClientOptions["getHeaders"]>;
  private fetchImpl: typeof fetch;

  constructor(opts: ClientOptions) {
    this.baseUrl = opts.baseUrl.replace(/\/$/, "");
    this.getHeaders = opts.getHeaders ?? (() => ({}));
    this.fetchImpl = opts.fetch ?? ((...args) => fetch(...args));
  }

  private async request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
    const headers: Record<string, string> = { ...(await this.getHeaders()) };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const resp = await this.fetchImpl(`${this.baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
    if (!resp.ok) {
      let detail: unknown = resp.statusText;
      try {
        detail = (await resp.json()).detail ?? detail;
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(resp.status, detail);
    }
    if (resp.status === 204) return undefined as T;
    const type = resp.headers.get("content-type") ?? "";
    return (type.includes("application/json") ? resp.json() : resp.text()) as Promise<T>;
  }

  // ---------------------------------------------------------------- conversations

  listConversations() {
    return this.request<{ conversations: Conversation[] }>("GET", "/chat/conversations").then((r) => r.conversations);
  }
  createConversation() {
    return this.request<{ id: string }>("POST", "/chat/conversations", {}).then((r) => r.id);
  }
  renameConversation(id: string, title: string) {
    return this.request("PATCH", `/chat/conversations/${id}`, { title });
  }
  deleteConversation(id: string) {
    return this.request<void>("DELETE", `/chat/conversations/${id}`);
  }
  getMessages(id: string) {
    return this.request<{ messages: StoredMessage[] }>("GET", `/chat/conversations/${id}/messages`).then(
      (r) => r.messages,
    );
  }

  /** Streams the reply. Abort with `signal` (the server then charges only text already sent). */
  async *sendMessage(conversationId: string, text: string, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const resp = await this.fetchImpl(`${this.baseUrl}/chat/conversations/${conversationId}/messages`, {
      method: "POST",
      headers: { ...(await this.getHeaders()), "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ text }),
      signal,
    });
    if (!resp.ok || !resp.body) throw new ApiError(resp.status, resp.statusText);
    yield* readSSE(resp.body);
  }

  sendFeedback(messageId: string, rating: "up" | "down", reason?: string, comment?: string) {
    return this.request<void>("POST", `/chat/messages/${messageId}/feedback`, { rating, reason, comment });
  }

  // ---------------------------------------------------------------- actions

  confirmAction(id: string) {
    return this.request<ActionView>("POST", `/chat/actions/${id}/confirm`);
  }
  cancelAction(id: string) {
    return this.request<ActionView>("POST", `/chat/actions/${id}/cancel`);
  }
  undoAction(id: string) {
    return this.request<{ proposal: ActionProposal }>("POST", `/chat/actions/${id}/undo`).then((r) => r.proposal);
  }

  // ---------------------------------------------------------------- wallet & billing

  getWallet() {
    return this.request<Wallet>("GET", "/chat/wallet");
  }
  listPacks() {
    return this.request<{ packs: Pack[] }>("GET", "/chat/packs").then((r) => r.packs);
  }
  checkout(packId: string) {
    return this.request<CheckoutResult>("POST", "/chat/billing/checkout", { pack_id: packId });
  }
  /** This org's token pack orders (org admins). */
  listOrders() {
    return this.request<{ orders: PackOrder[] }>("GET", "/chat/billing/orders").then((r) => r.orders);
  }
  getSubscription() {
    return this.request<{ subscription: Subscription | null; capacity_tokens: number }>(
      "GET",
      "/chat/billing/subscription",
    );
  }
  listInvoices() {
    return this.request<{ invoices: Invoice[] }>("GET", "/chat/billing/invoices").then((r) => r.invoices);
  }
  invoiceUsageCsv(id: string) {
    return this.request<string>("GET", `/chat/billing/invoices/${id}/usage.csv`);
  }
  listCaps() {
    return this.request<{ caps: Cap[] }>("GET", "/chat/caps").then((r) => r.caps);
  }

  // ---------------------------------------------------------------- org admin

  setCap(cap: Omit<Cap, "cap_id">) {
    return this.request<{ cap_id: string }>("PUT", "/chat/caps", cap);
  }
  deleteCap(capId: string) {
    return this.request<void>("DELETE", `/chat/caps/${capId}`);
  }
  getOrgSettings() {
    return this.request<OrgSettings>("GET", "/chat/settings");
  }
  setTrainingConsent(consent: boolean) {
    return this.request<{ training_consent: boolean }>("PUT", "/chat/settings/training-consent", { consent });
  }
  getActionCatalog() {
    return this.request<{ actions: ActionCatalogItem[] }>("GET", "/chat/action-catalog").then((r) => r.actions);
  }
  getActionRules() {
    return this.request<ActionRules>("GET", "/chat/action-rules");
  }
  updateActionRules(rules: Partial<ActionRules>) {
    return this.request<ActionRules>("PUT", "/chat/action-rules", rules);
  }
  listActions(status?: string) {
    const q = status ? `?status=${encodeURIComponent(status)}` : "";
    return this.request<{ actions: ActionView[] }>("GET", `/chat/actions${q}`).then((r) => r.actions);
  }
  approveAction(id: string) {
    return this.request<ActionView>("POST", `/chat/actions/${id}/approve`);
  }
  rejectAction(id: string, reason?: string) {
    return this.request<ActionView>("POST", `/chat/actions/${id}/reject`, { reason });
  }
  listPlans() {
    return this.request<{ plans: Plan[] }>("GET", "/chat/plans").then((r) => r.plans);
  }
  subscribe(planId: string, spendLimitMinor?: number | null) {
    return this.request<{ invoice_id: string | null }>("POST", "/chat/billing/subscription", {
      plan_id: planId,
      spend_limit_minor: spendLimitMinor ?? null,
    });
  }
  updateSubscription(body: { plan_id?: string; spend_limit_minor?: number; remove_spend_limit?: boolean }) {
    return this.request<{ change?: string; subscription: Subscription }>("PUT", "/chat/billing/subscription", body);
  }
  getBillingProfile() {
    return this.request<{ profile: BillingProfile | null }>("GET", "/chat/billing/profile").then((r) => r.profile);
  }
  updateBillingProfile(profile: BillingProfile) {
    return this.request("PUT", "/chat/billing/profile", profile);
  }

  // ---------------------------------------------------------------- organisation data (Data tab)

  getDataSummary() {
    return this.request<DataSummary>("GET", "/chat/data/summary");
  }
  listDataClients() {
    return this.request<{ clients: DataClient[] }>("GET", "/chat/data/clients").then((r) => r.clients);
  }
  createDataClient(name: string) {
    return this.request<DataClient>("POST", "/chat/data/clients", { name });
  }
  renameDataClient(clientId: string, name: string) {
    return this.request<DataClient>("PATCH", `/chat/data/clients/${encodeURIComponent(clientId)}`, { name });
  }
  deleteDataClient(clientId: string) {
    return this.request<{ campaigns: number; daily_rows: number }>("DELETE", `/chat/data/clients/${encodeURIComponent(clientId)}`);
  }
  listDataCampaigns() {
    return this.request<{ campaigns: DataCampaign[] }>("GET", "/chat/data/campaigns").then((r) => r.campaigns);
  }
  createDataCampaign(campaign: Omit<DataCampaign, "campaign_id">) {
    return this.request<DataCampaign>("POST", "/chat/data/campaigns", campaign);
  }
  updateDataCampaign(campaignId: string, changes: Partial<Omit<DataCampaign, "campaign_id">>) {
    return this.request<DataCampaign>("PATCH", `/chat/data/campaigns/${encodeURIComponent(campaignId)}`, changes);
  }
  deleteDataCampaign(campaignId: string) {
    return this.request<{ daily_rows: number }>("DELETE", `/chat/data/campaigns/${encodeURIComponent(campaignId)}`);
  }
  listDailyResults(campaignId: string) {
    return this.request<{ campaign: DataCampaign; days: DailyResult[] }>(
      "GET",
      `/chat/data/campaigns/${encodeURIComponent(campaignId)}/daily`,
    );
  }
  saveDailyResult(campaignId: string, day: string, metrics: DailyMetrics) {
    return this.request<DailyResult>("PUT", `/chat/data/campaigns/${encodeURIComponent(campaignId)}/daily/${day}`, metrics);
  }
  deleteDailyResult(campaignId: string, day: string) {
    return this.request("DELETE", `/chat/data/campaigns/${encodeURIComponent(campaignId)}/daily/${day}`);
  }
  /** Upload a .csv or .xlsx export. Returns the checked preview; nothing is saved until commitImport. */
  async uploadImport(file: Blob, filename: string): Promise<ImportPreview> {
    const headers: Record<string, string> = {
      ...(await this.getHeaders()),
      "Content-Type": "application/octet-stream",
    };
    const resp = await this.fetchImpl(`${this.baseUrl}/chat/data/imports?filename=${encodeURIComponent(filename)}`, {
      method: "POST",
      headers,
      body: file,
    });
    if (!resp.ok) {
      let detail: unknown = resp.status === 413 ? "The file is too large." : resp.statusText;
      try {
        detail = (await resp.json()).detail ?? detail;
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(resp.status, detail);
    }
    return resp.json() as Promise<ImportPreview>;
  }
  /** Change matched columns; skipColumns / keepColumns choose which extra columns are kept. */
  remapImport(
    importId: string,
    mapping: Partial<Record<DataField, string | null>>,
    columns: {
      skip_columns?: string[];
      keep_columns?: string[];
      breakdown_columns?: string[];
      not_breakdown_columns?: string[];
    } = {},
  ) {
    return this.request<ImportPreview>("PUT", `/chat/data/imports/${importId}/mapping`, { mapping, ...columns });
  }
  commitImport(importId: string, fill: { client_name?: string; platform?: string }) {
    return this.request<ImportPreview>("POST", `/chat/data/imports/${importId}/commit`, fill);
  }
  discardImport(importId: string) {
    return this.request("DELETE", `/chat/data/imports/${importId}`);
  }
  listImports() {
    return this.request<{ imports: ImportHistoryItem[] }>("GET", "/chat/data/imports").then((r) => r.imports);
  }
  loadSampleData() {
    return this.request<{ clients: number; campaigns: number; daily_rows: number }>("POST", "/chat/data/sample");
  }
  deleteAllData() {
    return this.request<{ clients: number; campaigns: number; daily_rows: number }>("DELETE", "/chat/data/all");
  }
  importTemplateCsv() {
    return this.request<string>("GET", "/chat/data/template.csv");
  }

  // ---------------------------------------------------------------- ad platform connections

  listConnectors() {
    return this.request<{ platforms: ConnectorPlatform[]; connections: Connection[]; can_manage: boolean }>(
      "GET",
      "/chat/connectors",
    );
  }
  /** The platform's sign-in address; the browser goes there and comes back to /?connection=<id>. */
  startConnector(platform: string) {
    return this.request<{ authorize_url: string }>("POST", `/chat/connectors/${encodeURIComponent(platform)}/start`);
  }
  connectorAccounts(connectionId: string) {
    return this.request<{ accounts: ConnectionAccount[] }>("GET", `/chat/connectors/${connectionId}/accounts`).then(
      (r) => r.accounts,
    );
  }
  updateConnection(connectionId: string, changes: ConnectionChanges) {
    return this.request<Connection>("PATCH", `/chat/connectors/${connectionId}`, changes);
  }
  syncConnection(connectionId: string) {
    return this.request<Connection>("POST", `/chat/connectors/${connectionId}/sync`);
  }
  connectionRuns(connectionId: string) {
    return this.request<{ runs: SyncRun[] }>("GET", `/chat/connectors/${connectionId}/runs`).then((r) => r.runs);
  }
  disconnect(connectionId: string) {
    return this.request("DELETE", `/chat/connectors/${connectionId}`);
  }

  // ---------------------------------------------------------------- the field catalogue

  listFields() {
    return this.request<{ core: CoreField[]; fields: CatalogueField[]; breakdowns?: Breakdown[]; can_edit: boolean }>(
      "GET",
      "/chat/data/fields",
    );
  }
  updateField(key: string, changes: FieldChanges) {
    return this.request<CatalogueField>("PATCH", `/chat/data/fields/${encodeURIComponent(key)}`, changes);
  }

  // ---------------------------------------------------------------- charts and dashboards

  /** Figures for one chart. clientId is a dashboard's client filter (used when the chart has no client of its own). */
  queryChart(chart: ChartSpec, range: RangeSpec, clientId?: string | null, signal?: AbortSignal) {
    return this.request<ChartData>("POST", "/chat/data/query", { chart, range, client_id: clientId ?? null }, signal);
  }
  listDashboards() {
    return this.request<{ dashboards: DashboardSummary[]; can_edit: boolean }>("GET", "/chat/dashboards");
  }
  createDashboard(name: string, starter = false) {
    return this.request<Dashboard>("POST", "/chat/dashboards", { name, starter });
  }
  getDashboard(dashboardId: string) {
    return this.request<Dashboard>("GET", `/chat/dashboards/${dashboardId}`);
  }
  updateDashboard(dashboardId: string, changes: { name?: string; filters?: DashboardFilters; tiles?: Tile[] }) {
    return this.request<Dashboard>("PATCH", `/chat/dashboards/${dashboardId}`, changes);
  }
  addDashboardTile(dashboardId: string, tile: ChartSpec) {
    return this.request<Dashboard>("POST", `/chat/dashboards/${dashboardId}/tiles`, tile);
  }
  deleteDashboard(dashboardId: string) {
    return this.request("DELETE", `/chat/dashboards/${dashboardId}`);
  }

  // ---------------------------------------------------------------- user accounts (CHAT_AUTH_PROVIDER=accounts)

  /** How someone can sign in (404 when the server uses another sign-in, e.g. invite links). */
  signInOptions(email?: string) {
    return this.request<SignInOptions>("GET", `/auth/options${email ? `?email=${encodeURIComponent(email)}` : ""}`);
  }
  /** Where to send the browser to sign in with an SSO connection. */
  ssoStartUrl(connection: string, returnTo = "/", loginHint?: string) {
    const q = new URLSearchParams({ connection, return_to: returnTo });
    if (loginHint) q.set("login_hint", loginHint);
    return `${this.baseUrl}/auth/sso/start?${q}`;
  }
  login(email: string, password: string) {
    return this.request<{ must_change_password: boolean }>("POST", "/auth/login", { email, password });
  }
  logout() {
    return this.request("POST", "/auth/logout");
  }
  accountMe() {
    return this.request<AccountMe>("GET", "/auth/me");
  }
  changePassword(newPassword: string, current?: string) {
    return this.request("POST", "/auth/password", { new: newPassword, current: current ?? null });
  }
  requestAccess(req: { join_code?: string; org_id?: string; note?: string }) {
    return this.request<{ org_id: string; name: string; status: string }>("POST", "/auth/requests", req);
  }
  cancelAccessRequest(orgId: string) {
    return this.request("DELETE", `/auth/requests/${orgId}`);
  }
  teamMembers() {
    return this.request<{ members: TeamMember[]; roles: Record<MemberRole, string> }>("GET", "/chat/team/members");
  }
  addTeamMember(m: { email: string; name?: string; role: MemberRole; password?: string; generate_password?: boolean }) {
    return this.request<{ user_id: string; email: string; role: MemberRole; temporary_password?: string }>("POST", "/chat/team/members", m);
  }
  approveMember(userId: string, role: MemberRole) {
    return this.request("POST", `/chat/team/members/${userId}/approve`, { role });
  }
  rejectMember(userId: string) {
    return this.request("POST", `/chat/team/members/${userId}/reject`);
  }
  setMemberRole(userId: string, role: MemberRole) {
    return this.request("PATCH", `/chat/team/members/${userId}`, { role });
  }
  removeMember(userId: string) {
    return this.request("DELETE", `/chat/team/members/${userId}`);
  }
  /** Limit someone to some clients (null = every client): they then only view those clients' data. */
  setMemberClients(userId: string, clientIds: string[] | null) {
    return this.request<{ user_id: string; client_ids: string[] | null }>(
      "PUT",
      `/chat/team/members/${userId}/clients`,
      { client_ids: clientIds },
    );
  }
  resetMemberPassword(userId: string) {
    return this.request<{ temporary_password?: string }>("POST", `/chat/team/members/${userId}/password`, { generate_password: true });
  }
  teamAccount() {
    return this.request<TeamAccount>("GET", "/chat/team/account");
  }
  rotateJoinCode() {
    return this.request<{ join_code: string }>("POST", "/chat/team/account/join-code");
  }
  addTeamDomain(domain: string) {
    return this.request<{ domain: string; verified: boolean }>("POST", "/chat/team/account/domains", { domain });
  }
  removeTeamDomain(domain: string) {
    return this.request("DELETE", `/chat/team/account/domains/${encodeURIComponent(domain)}`);
  }
  saveSso(sso: { provider: string; issuer?: string; client_id?: string; client_secret?: string; tenant_id?: string; enforce: boolean; enabled: boolean }) {
    return this.request<TeamAccount["sso"]>("PUT", "/chat/team/account/sso", sso);
  }
  listAgencies() {
    return this.request<{ agencies: AgencySummary[] }>("GET", "/chat/admin/agencies").then((r) => r.agencies);
  }
  createAgency(a: { name: string; admin_email?: string; admin_name?: string }) {
    return this.request<{ org_id: string; name: string; join_code: string; admin?: { email: string }; temporary_password?: string }>(
      "POST",
      "/chat/admin/agencies",
      a,
    );
  }
  verifyDomain(domain: string) {
    return this.request("POST", `/chat/admin/domains/${encodeURIComponent(domain)}/verify`);
  }
}
