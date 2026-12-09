/** Types mirroring the chat service contract (docs/contracts/CONTRACTS.md). */

export type BillingMode = "shadow" | "live";

export interface Conversation {
  id: string;
  title: string | null;
  updated_at: string;
}

export interface StoredMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tokens_charged: number | null;
  created_at: string;
  /** Charts shown with the answer (assistant messages). */
  attachments?: ({ type: "chart" } & ChartData)[];
}

export interface Bucket {
  source: "free_trial" | "plan_monthly" | "pack" | "goodwill";
  remaining: number;
  expires_at: string | null;
}

export interface Wallet {
  tokens_available: number;
  tokens_reserved: number;
  spendable: number;
  low_balance: boolean;
  billing_mode: BillingMode;
  buckets: Bucket[];
}

export interface UsageAlert {
  scope: string;
  period: string;
  threshold: number;
  used: number;
  limit: number;
}

export interface MessageEnd {
  message_id: string;
  billable_input_tokens: number;
  billable_output_tokens: number;
  tokens_charged: number;
  billing_mode: BillingMode;
  balance_after: number;
  low_balance: boolean;
  alerts?: UsageAlert[];
  quality_flags?: { ungrounded_numbers?: string[] };
}

export interface ChatError {
  code: string;
  message: string;
  charged: false;
}

export type ActionState = Record<string, unknown>;

export interface ActionProposal {
  action_id: string;
  tool: string;
  label: string;
  risk_tier: 1 | 2 | 3;
  target_id: string | null;
  before: ActionState;
  after: ActionState;
  warnings: string[];
  requires_second_approval: boolean;
  expires_at: string;
  undo_of: string | null;
}

export interface ActionView {
  action_id: string;
  tool: string;
  label: string;
  status:
    | "proposed"
    | "awaiting_second_approval"
    | "confirmed"
    | "executing"
    | "executed"
    | "failed"
    | "cancelled"
    | "expired"
    | "rejected"
    | "undone";
  summary: string | null;
  error: string | null;
  undo_available: boolean;
  risk_tier?: 1 | 2 | 3;
  target_id?: string | null;
  before?: ActionState | null;
  after?: ActionState | null;
  warnings?: string[];
  requested_by?: string;
  confirmed_by?: string | null;
}

export type StreamEvent =
  | { event: "message.start"; data: { message_id: string; conversation_id: string } }
  | { event: "tool.start"; data: { tool: string; label: string } }
  | { event: "tool.end"; data: { tool: string; ok: boolean } }
  | { event: "token"; data: { text: string } }
  | { event: "action.proposed"; data: ActionProposal }
  | { event: "action.executed"; data: ActionView }
  | { event: "message.end"; data: MessageEnd }
  | { event: "chart"; data: ChartData }
  | { event: "heartbeat"; data: Record<string, never> }
  | { event: "error"; data: ChatError };

export interface Pack {
  pack_id: string;
  tokens: number;
  price_minor: number;
  currency: string;
  validity_days: number;
}

export interface CheckoutResult {
  /** Payment provider's page; null with manual billing (pay by invoice / bank transfer instead). */
  checkout_url: string | null;
  provider_payment_id: string;
  manual?: boolean;
  instructions?: string | null;
  amount_minor?: number;
  currency?: string;
}

export interface PackOrder {
  reference: string;
  pack_id: string;
  provider: string;
  amount_minor: number;
  currency: string;
  status: "pending" | "paid" | "refunded" | "disputed" | "failed";
  created_at: string;
}

export interface Invoice {
  invoice_id: string;
  invoice_number: string | null;
  kind: string;
  status: string;
  currency: string;
  period_start: string;
  period_end: string;
  total_minor: number;
}

export interface Subscription {
  plan_id: string;
  plan_name: string;
  status: string;
  current_period_start: string;
  current_period_end: string;
  spend_limit_minor: number | null;
  pending_plan_id: string | null;
  currency: string;
  monthly_fee_minor: number;
  monthly_included_tokens: number;
}

export interface Cap {
  cap_id: string;
  scope_type: "org" | "workspace" | "user";
  scope_id: string;
  period: "day" | "month";
  max_tokens: number;
  hard: boolean;
}

export interface OrgSettings {
  org_id: string;
  chat_enabled: boolean;
  billing_mode: BillingMode;
  timezone: string;
  currency: string;
  training_consent: boolean;
}

export interface ActionCatalogItem {
  name: string;
  label: string;
  risk_tier: 1 | 2 | 3;
  reversible: boolean;
}

export interface ActionRules {
  write_actions_enabled: boolean;
  max_budget_change_pct: number;
  max_budget_change_abs_minor: number | null;
  second_approval_above_minor: number | null;
  daily_spend_change_cap_minor: number | null;
  tier1_requires_confirmation: boolean;
  roles_by_tier: Record<string, string[]>;
  blocked_tools: string[];
}

export interface Plan {
  plan_id: string;
  name: string;
  monthly_fee_minor: number;
  currency: string;
  monthly_included_tokens: number;
  overage_allowed: boolean;
  price_per_1m_tokens_minor: number | null;
}

export interface BillingProfile {
  legal_name: string;
  address: Record<string, string>;
  tax_id: string | null;
  country: string;
  billing_email: string;
}

// ------------------------------------------------------------------ organisation data (Data tab)

export type DataField =
  | "date"
  | "client"
  | "campaign"
  | "campaign_id"
  | "platform"
  | "spend"
  | "impressions"
  | "clicks"
  | "conversions"
  | "revenue";

export interface DataSummary {
  clients: number;
  campaigns: number;
  daily_rows: number;
  date_from: string | null;
  date_to: string | null;
  updated_at: string | null;
  total_spend: number;
  can_edit: boolean;
  can_delete: boolean;
  assistant_reads_this_data: boolean;
  /** This person sees only some of the agency's clients (their admin chose which). */
  limited_to_some_clients?: boolean;
  platforms: { id: string; label: string }[];
  fields: DataField[];
  max_upload_bytes: number;
}

export interface DataClient {
  client_id: string;
  name: string;
  campaigns?: number;
}

export interface DataCampaign {
  campaign_id: string;
  client_id: string;
  name: string;
  platform: string;
  status: "active" | "paused" | "ended";
  budget: number | null;
  flight_start: string | null;
  flight_end: string | null;
}

export interface DailyMetrics {
  impressions: number;
  clicks: number;
  spend: number;
  conversions: number;
  revenue: number;
}

export interface DailyResult extends DailyMetrics {
  day: string;
}

export interface ImportProblem {
  row: number;
  column: string;
  value: string;
  problem: string;
}

export interface ImportPreview {
  import_id: string;
  filename: string;
  status: "preview" | "imported" | "discarded";
  header: string[];
  mapping: Record<DataField, string | null>;
  unmapped_columns: string[];
  missing_required: DataField[];
  blocking: string | null;
  needs: ("client" | "platform")[];
  rows_in_file: number;
  rows_ok: number;
  rows_rejected: number;
  rows_skipped: number;
  daily_rows: number;
  rows_combined: number;
  date_from: string | null;
  date_to: string | null;
  totals: DailyMetrics;
  campaigns: { client: string | null; campaign: string; platform: string | null; days: number; spend: number; new: boolean }[];
  errors: ImportProblem[];
  errors_total: number;
  warnings: string[];
  sample: ({ date: string; client: string | null; campaign: string; platform: string | null } & DailyMetrics)[];
  /** Every other column, kept as an extra field. */
  extra_fields?: ExtraFieldPreview[];
  /** Columns the user chose not to keep. */
  skipped_columns?: string[];
  /** The file's level: "Campaign", or e.g. "Ad group × Keyword × Match type". */
  level?: string;
  /** Columns that split a campaign's day into finer rows (ad group, keyword, device, …). */
  breakdowns?: ImportBreakdown[];
  detail_rows?: number;
  imported?: {
    daily_rows: number;
    new_clients: number;
    new_campaigns: number;
    rows_rejected: number;
    extra_fields?: number;
    new_fields?: number;
    level?: string;
    detail_rows?: number;
    /** Campaign days whose campaign-level figures were kept (not replaced by totals from finer rows). */
    campaign_days_kept?: number;
    client_name: string | null;
    platform: string | null;
  };
}

export interface ImportHistoryItem {
  import_id: string;
  filename: string;
  status: "preview" | "imported";
  by: string | null;
  created_at: string;
  committed_at: string | null;
  date_from: string | null;
  date_to: string | null;
  rows_ok: number | null;
  rows_rejected: number | null;
  imported: ImportPreview["imported"] | null;
}

// ------------------------------------------------------------------ charts and dashboards

export type ChartMetric = "spend" | "impressions" | "clicks" | "conversions" | "revenue" | "ctr_pct" | "cpc" | "cpm" | "cpa" | "roas";
export type ChartKind = "number" | "line" | "bar" | "table";
export type ChartGroup = "auto" | "day" | "week" | "month" | "campaign" | "client" | "platform" | (string & {});
export type RangePreset = "last_7_days" | "last_30_days" | "last_90_days" | "this_month" | "last_month" | "all" | "custom";

/** What to chart (the date range is separate: a dashboard's range applies to all its tiles). */
export interface ChartSpec {
  kind: ChartKind;
  /** A core measure or an extra field's key. */
  metric?: ChartMetric | string;
  /** A table's extra columns (field keys, up to 10). */
  fields?: string[];
  /** Only rows with these breakdown values, e.g. { device: "Mobile" }. */
  filters?: Record<string, string>;
  group?: ChartGroup;
  /** One line per platform, or per value of a breakdown such as device or age. */
  split_by?: string;
  client_id?: string;
  campaign_id?: string;
  platform?: string;
  title?: string;
}

export interface Tile extends ChartSpec {
  id: string;
}

export interface RangeSpec {
  preset: RangePreset;
  date_from?: string | null;
  date_to?: string | null;
}

export interface ChartData {
  kind: ChartKind;
  title: string;
  metric: ChartMetric | string;
  metric_label: string;
  unit: "money" | "count" | "number" | "percent" | "ratio";
  /** How an extra field adds up ("average weighted by impressions"). */
  how?: string;
  currency: string;
  date_from: string;
  date_to: string;
  range_label: string | null;
  scope: string | null;
  /** The report level the figures come from, when finer than campaign ("Ad group × Keyword"). */
  level?: string;
  data_as_of: string | null;
  spec: ChartSpec;
  note?: string;
  // number
  value?: number | null;
  previous?: number | null;
  previous_from?: string;
  previous_to?: string;
  change_pct?: number | null;
  up_is_good?: boolean | null;
  // line
  grain?: "day" | "week" | "month";
  x?: string[];
  /** slot: a fixed colour for a breakdown value (null = the shared "other" colour). */
  series?: { key: string; name: string; values: (number | null)[]; slot?: number | null }[];
  // bar
  bars?: { key: string; name: string; value: number | null; other?: boolean }[];
  // table
  columns?: string[];
  column_labels?: Record<string, string>;
  column_units?: Record<string, FieldUnit>;
  rows?: ({ key: string; name: string } & Record<string, number | string | null>)[];
  totals?: Record<string, number | null>;
  rows_truncated?: boolean;
}

export interface DashboardFilters {
  range: RangeSpec;
  client_id: string | null;
}

export interface Dashboard {
  dashboard_id: string;
  name: string;
  filters: DashboardFilters;
  tiles: Tile[];
  updated_at: string;
}

export interface DashboardSummary {
  dashboard_id: string;
  name: string;
  tiles: number;
  updated_at: string;
}

// ------------------------------------------------------------------ the field catalogue (every imported column)

export type FieldUnit = "money" | "count" | "number" | "percent" | "text";
export type FieldAggregation = "sum" | "weighted_avg" | "avg" | "last" | "none";
export type FieldWeight = "impressions" | "clicks" | "conversions" | "spend";

export interface ExtraFieldPreview {
  column: string;
  key: string;
  label: string;
  unit: FieldUnit;
  aggregation: FieldAggregation;
  weight: FieldWeight | null;
  how: string;
  /** Rows with a value. */
  filled: number;
  /** Not yet in the organisation's field list. */
  new: boolean;
}

export interface CatalogueField {
  key: string;
  label: string;
  unit: FieldUnit;
  aggregation: FieldAggregation;
  weight: FieldWeight | null;
  how: string;
  platforms: string[];
  aliases: string[];
  description: string | null;
  hidden: boolean;
  /** A level or breakdown (keyword, device, …) rather than a figure. */
  is_dimension?: boolean;
  core: false;
  updated_at: string;
}

export interface ImportBreakdown {
  column: string;
  key: string;
  label: string;
  /** Worked out by us (the column's value changes within a campaign's day) rather than known by name. */
  auto: boolean;
  values: number;
  sample: string[];
}

export interface Breakdown {
  key: string;
  label: string;
  /** The report levels that have it ("Ad group × Keyword × Match type"). */
  levels: string[];
  top_values: string[];
  can_split_lines: boolean;
}

export interface CoreField {
  key: string;
  label: string;
  unit: string;
  how: string;
  core: true;
}

export interface FieldChanges {
  label?: string;
  unit?: FieldUnit;
  aggregation?: FieldAggregation;
  weight?: FieldWeight | null;
  description?: string | null;
  hidden?: boolean;
}

// ------------------------------------------------------------------ user accounts (CHAT_AUTH_PROVIDER=accounts)

export type MemberRole = "member" | "planner" | "org_admin";

export interface SignInOptions {
  providers: { connection: string; label: string }[];
  password: boolean;
  agency_sso: { connection: string; label: string } | null;
}

export interface Membership {
  org_id: string;
  name: string;
  role: MemberRole;
  status: "active" | "pending" | "rejected";
  requested_at: string | null;
  decided_at: string | null;
}

export interface AccountMe {
  user: { user_id: string; email: string; name: string; is_staff: boolean; must_change_password: boolean; has_password: boolean };
  sso: boolean;
  memberships: Membership[];
  suggested: { org_id: string; name: string }[];
  agencies: AgencySummary[] | null;
}

export interface AgencySummary {
  org_id: string;
  name: string;
  status: string;
  members: number;
}

export interface TeamMember {
  user_id: string;
  email: string;
  name: string;
  role: MemberRole;
  status: "active" | "pending";
  request_note: string | null;
  requested_at: string | null;
  last_login_at: string | null;
  sign_in: ("sso" | "password")[];
  disabled: boolean;
  can_reset_password: boolean;
  /** The clients this person may see (null = every client). Admins always see every client. */
  client_ids?: string[] | null;
}

export interface SSOSettings {
  provider: "google" | "microsoft" | "oidc" | "saml";
  issuer: string | null;
  client_id: string | null;
  tenant_id: string | null;
  enforce: boolean;
  enabled: boolean;
  has_secret: boolean;
}

export interface TeamAccount {
  org_id: string;
  name: string;
  join_code: string;
  status: string;
  domains: { domain: string; verified: boolean }[];
  sso: SSOSettings | null;
  redirect_uri: string;
  platform: { google: boolean; microsoft: boolean };
}

// ------------------------------------------------------------------ ad platform connections

export interface ConnectorPlatform {
  platform: string;
  label: string;
  /** Its app keys are set on this server; otherwise it shows as needing setup. */
  configured: boolean;
  note: string;
  levels: { key: string; label: string; default: boolean }[];
}

export interface ConnectionAccount {
  id: string;
  name: string;
  currency: string | null;
  timezone: string | null;
  /** The client this account's figures belong to. */
  client_name?: string;
}

export interface SyncRun {
  run_id: string;
  kind: "first" | "scheduled" | "manual";
  status: "running" | "ok" | "error";
  date_from: string | null;
  date_to: string | null;
  summary: Record<string, { name: string; from: string; to: string } & Record<string, unknown>> | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface Connection {
  connection_id: string;
  platform: string;
  platform_label: string;
  /** Who connected it on the platform (e.g. the Google account). */
  name: string;
  status: "setup" | "active" | "syncing" | "error" | "reconnect" | "paused";
  accounts: ConnectionAccount[];
  settings: { levels: string[]; history_days?: number; conversion_action?: string | null };
  last_sync_at: string | null;
  last_success_at: string | null;
  synced_through: string | null;
  last_error: string | null;
  sync_requested: boolean;
  created_at: string;
  last_run: SyncRun | null;
}

export interface ConnectionChanges {
  accounts?: { id: string; client_name: string }[];
  levels?: string[];
  history_days?: number;
  conversion_action?: string | null;
  paused?: boolean;
}
