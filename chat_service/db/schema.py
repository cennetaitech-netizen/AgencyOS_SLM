"""Database schema: the shared contract for all workstreams.

Covers Milestone M1 (wallet, chat, feedback) and the tables M2 needs (actions, plans, caps, invoices),
so every workstream builds against the same schema from day one.
See docs/IMPLEMENTATION_GUIDE.md Section 6.1, Phase 9 and Phase 10.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    Sequence,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> Column:
    return Column(
        name,
        DateTime(timezone=True),
        nullable=nullable,
        server_default=func.now() if default_now else None,
    )


# --------------------------------------------------------------------------- wallet & metering

chat_wallets = Table(
    "chat_wallets",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("tokens_available", BigInteger, nullable=False, server_default="0"),
    Column("tokens_reserved", BigInteger, nullable=False, server_default="0"),
    _ts("updated_at"),
    CheckConstraint("tokens_available >= 0", name="available_non_negative"),
    CheckConstraint("tokens_reserved >= 0", name="reserved_non_negative"),
    CheckConstraint("tokens_reserved <= tokens_available", name="reserved_within_available"),
)

chat_credit_buckets = Table(
    "chat_credit_buckets",
    metadata,
    Column("bucket_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("source", String(32), nullable=False),
    Column("tokens_granted", BigInteger, nullable=False),
    Column("tokens_used", BigInteger, nullable=False, server_default="0"),
    _ts("granted_at"),
    _ts("expires_at", nullable=True, default_now=False),
    Column("status", String(16), nullable=False, server_default="active"),
    Column("payment_id", UUID(as_uuid=True), nullable=True),
    Column("granted_by", UUID(as_uuid=True), nullable=True),
    Column("note", Text, nullable=True),
    CheckConstraint("source IN ('free_trial','plan_monthly','pack','goodwill')", name="source_valid"),
    CheckConstraint("status IN ('active','exhausted','expired','reversed')", name="status_valid"),
    CheckConstraint("tokens_granted > 0", name="granted_positive"),
    CheckConstraint("tokens_used >= 0 AND tokens_used <= tokens_granted", name="used_within_granted"),
)
Index(
    "uq_chat_one_free_trial_per_org",
    chat_credit_buckets.c.org_id,
    unique=True,
    postgresql_where=text("source = 'free_trial'"),
)

chat_reservations = Table(
    "chat_reservations",
    metadata,
    Column("reservation_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("conversation_id", UUID(as_uuid=True), nullable=False),
    Column("message_id", UUID(as_uuid=True), nullable=False, unique=True),
    Column("tokens_reserved", BigInteger, nullable=False),
    Column("overage_reserved", BigInteger, nullable=False, server_default="0"),  # part beyond the buckets
    Column("status", String(16), nullable=False),
    _ts("created_at"),
    _ts("expires_at", default_now=False),
    CheckConstraint("tokens_reserved > 0", name="reserved_positive"),
    CheckConstraint("overage_reserved >= 0 AND overage_reserved <= tokens_reserved", name="overage_within"),
    CheckConstraint("status IN ('held','settled','released','expired')", name="status_valid"),
)

chat_usage_events = Table(
    "chat_usage_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    _ts("occurred_at"),
    Column("org_id", UUID(as_uuid=True), nullable=False),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("workspace_id", UUID(as_uuid=True), nullable=True),
    Column("client_id", String(128), nullable=True),
    Column("conversation_id", UUID(as_uuid=True), nullable=False),
    Column("message_id", UUID(as_uuid=True), nullable=False, unique=True),
    Column("billable_input_tokens", Integer, nullable=False),
    Column("billable_output_tokens", Integer, nullable=False),
    Column("tokens_charged", Integer, nullable=False),
    Column("overage_tokens", Integer, nullable=False, server_default="0"),  # part of tokens_charged billed as overage
    Column("billing_tokenizer_version", String(64), nullable=False),
    Column("host_prompt_tokens", Integer, nullable=True),
    Column("host_completion_tokens", Integer, nullable=True),
    Column("host_cached_prompt_tokens", Integer, nullable=True),  # subset of host_prompt_tokens (prefix cache hits)
    Column("model_name", String(128), nullable=False),
    Column("serving_host", String(16), nullable=False, server_default="primary"),
    Column("prompt_version", String(64), nullable=False),
    Column("steps", Integer, nullable=False, server_default="0"),
    Column("status", String(16), nullable=False),
    Column("reason", String(64), nullable=True),
    CheckConstraint("status IN ('charged','not_charged','shadow')", name="status_valid"),
)
Index("ix_chat_usage_events_org_time", chat_usage_events.c.org_id, chat_usage_events.c.occurred_at)

chat_bucket_debits = Table(
    "chat_bucket_debits",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("message_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("bucket_id", UUID(as_uuid=True), ForeignKey("chat_credit_buckets.bucket_id"), nullable=False),
    Column("tokens", BigInteger, nullable=False),
    CheckConstraint("tokens > 0", name="tokens_positive"),
)

# --------------------------------------------------------------------------- conversations

chat_conversations = Table(
    "chat_conversations",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("title", Text, nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
)
Index("ix_chat_conversations_user", chat_conversations.c.org_id, chat_conversations.c.user_id)

chat_messages = Table(
    "chat_messages",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "conversation_id",
        UUID(as_uuid=True),
        ForeignKey("chat_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("role", String(16), nullable=False),
    Column("content", Text, nullable=False),
    Column("tokens_charged", Integer, nullable=True),
    Column("prompt_version", String(64), nullable=True),
    Column("model_name", String(128), nullable=True),
    Column("flags", JSONB, nullable=True),  # quality flags, e.g. {"ungrounded_numbers": [...]}
    Column("attachments", JSONB, nullable=True),  # charts shown with the answer (encrypted like tool results)
    _ts("created_at"),
    CheckConstraint("role IN ('user','assistant')", name="role_valid"),
)

chat_tool_calls = Table(
    "chat_tool_calls",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "message_id",
        UUID(as_uuid=True),
        ForeignKey("chat_messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("step", Integer, nullable=False),
    Column("tool_name", String(128), nullable=False),
    Column("args", JSONB, nullable=False),
    Column("ok", Boolean, nullable=False),
    Column("result", JSONB, nullable=True),  # encrypt at rest at the storage layer; retention-limited
    Column("result_chars", Integer, nullable=True),
    Column("truncated", Boolean, nullable=True),
    Column("duration_ms", Integer, nullable=True),
    Column("error", Text, nullable=True),
    _ts("created_at"),
)

chat_feedback = Table(
    "chat_feedback",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "message_id",
        UUID(as_uuid=True),
        ForeignKey("chat_messages.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("rating", String(8), nullable=False),
    Column("reason", String(64), nullable=True),
    Column("comment", Text, nullable=True),
    _ts("created_at"),
    CheckConstraint("rating IN ('up','down')", name="rating_valid"),
    UniqueConstraint("message_id", "user_id", name="uq_chat_feedback_message_user"),
)

# --------------------------------------------------------------------------- org settings & billing profile

chat_org_settings = Table(
    "chat_org_settings",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("chat_enabled", Boolean, nullable=False, server_default="false"),
    Column("billing_mode", String(8), nullable=True),  # NULL = use global default
    Column("training_consent", Boolean, nullable=False, server_default="false"),
    _ts("training_consent_at", nullable=True, default_now=False),
    Column("training_consent_by", UUID(as_uuid=True), nullable=True),
    Column("timezone", String(64), nullable=False, server_default="UTC"),
    Column("currency", String(3), nullable=False, server_default="USD"),
    Column("model_pin", String(128), nullable=True),  # pin this org to a model version (rollout safety)
    _ts("updated_at"),
    CheckConstraint("billing_mode IS NULL OR billing_mode IN ('shadow','live')", name="mode_valid"),
)

chat_billing_profiles = Table(
    "chat_billing_profiles",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("legal_name", Text, nullable=False),
    Column("address", JSONB, nullable=False),
    Column("tax_id", String(64), nullable=True),
    Column("country", String(2), nullable=False),
    Column("billing_email", Text, nullable=False),
    _ts("updated_at"),
)

# --------------------------------------------------------------------------- packs & payments

chat_token_packs = Table(
    "chat_token_packs",
    metadata,
    Column("pack_id", String(64), primary_key=True),
    Column("tokens", BigInteger, nullable=False),
    Column("price_minor", BigInteger, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("validity_days", Integer, nullable=False),
    Column("active", Boolean, nullable=False, server_default="true"),
)

chat_payments = Table(
    "chat_payments",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("provider", String(32), nullable=False),
    Column("provider_payment_id", String(255), nullable=False, unique=True),
    Column("pack_id", String(64), ForeignKey("chat_token_packs.pack_id"), nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_by", UUID(as_uuid=True), nullable=True),
    _ts("created_at"),
    CheckConstraint("status IN ('pending','paid','refunded','disputed','failed')", name="status_valid"),
)

# --------------------------------------------------------------------------- actions (Phase 9)

chat_actions = Table(
    "chat_actions",
    metadata,
    Column("action_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("conversation_id", UUID(as_uuid=True), nullable=False),
    Column("message_id", UUID(as_uuid=True), nullable=False),
    Column("requested_by", UUID(as_uuid=True), nullable=False),
    Column("tool_name", String(128), nullable=False),
    Column("risk_tier", Integer, nullable=False),
    Column("args", JSONB, nullable=False),
    Column("before_state", JSONB, nullable=True),
    Column("proposed_after", JSONB, nullable=True),
    Column("rule_warnings", JSONB, nullable=True),
    Column("status", String(32), nullable=False),
    Column("confirmed_by", UUID(as_uuid=True), nullable=True),
    Column("second_approved_by", UUID(as_uuid=True), nullable=True),
    _ts("executed_at", nullable=True, default_now=False),
    Column("platform_response", JSONB, nullable=True),
    Column("undo_of", UUID(as_uuid=True), nullable=True),
    Column("target_id", String(128), nullable=True),
    Column("spend_change_minor", BigInteger, nullable=False, server_default="0"),
    Column("requires_second_approval", Boolean, nullable=False, server_default="false"),
    Column("error", Text, nullable=True),
    _ts("expires_at", default_now=False),
    _ts("created_at"),
    CheckConstraint("risk_tier IN (1,2,3)", name="tier_valid"),
    CheckConstraint(
        "status IN ('proposed','awaiting_second_approval','confirmed','executing','executed',"
        "'failed','cancelled','expired','rejected','undone')",
        name="status_valid",
    ),
)

chat_action_rules = Table(
    "chat_action_rules",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("write_actions_enabled", Boolean, nullable=False, server_default="false"),
    Column("max_budget_change_pct", Numeric, nullable=False, server_default="20"),
    Column("max_budget_change_abs_minor", BigInteger, nullable=True),
    Column("second_approval_above_minor", BigInteger, nullable=True),
    Column("daily_spend_change_cap_minor", BigInteger, nullable=True),
    Column("tier1_requires_confirmation", Boolean, nullable=False, server_default="true"),
    Column("roles_by_tier", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("blocked_tools", ARRAY(Text), nullable=False, server_default=text("'{}'")),
)

# --------------------------------------------------------------------------- plans, caps, invoices (Phase 10)

chat_plans = Table(
    "chat_plans",
    metadata,
    Column("plan_id", String(64), primary_key=True),
    Column("name", Text, nullable=False),
    Column("monthly_fee_minor", BigInteger, nullable=False, server_default="0"),
    Column("currency", String(3), nullable=False),
    Column("monthly_included_tokens", BigInteger, nullable=False, server_default="0"),
    Column("overage_allowed", Boolean, nullable=False, server_default="false"),
    Column("price_per_1m_tokens_minor", BigInteger, nullable=True),
    Column("max_output_tokens_per_msg", Integer, nullable=False, server_default="1200"),
    Column("requests_per_minute", Integer, nullable=False, server_default="20"),
    Column("active", Boolean, nullable=False, server_default="true"),
)

chat_subscriptions = Table(
    "chat_subscriptions",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("plan_id", String(64), ForeignKey("chat_plans.plan_id"), nullable=False),
    _ts("current_period_start", default_now=False),
    _ts("current_period_end", default_now=False),
    Column("spend_limit_minor", BigInteger, nullable=True),  # overage hard stop; NULL = no overage
    Column("status", String(16), nullable=False),
    Column("pending_plan_id", String(64), ForeignKey("chat_plans.plan_id"), nullable=True),  # downgrade at renewal
    _ts("past_due_since", nullable=True, default_now=False),
    Column("provider_subscription_id", String(255), nullable=True),
    _ts("updated_at"),
    CheckConstraint("status IN ('active','past_due','suspended','cancelled')", name="status_valid"),
)

chat_usage_caps = Table(
    "chat_usage_caps",
    metadata,
    Column("cap_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("scope_type", String(16), nullable=False),
    Column("scope_id", UUID(as_uuid=True), nullable=False),
    Column("period", String(8), nullable=False),
    Column("max_tokens", BigInteger, nullable=False),
    Column("hard", Boolean, nullable=False, server_default="true"),
    CheckConstraint("scope_type IN ('org','workspace','user')", name="scope_valid"),
    CheckConstraint("period IN ('day','month')", name="period_valid"),
)

chat_invoices = Table(
    "chat_invoices",
    metadata,
    Column("invoice_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("invoice_number", String(64), nullable=True, unique=True),
    _ts("period_start", default_now=False),
    _ts("period_end", default_now=False),
    Column("currency", String(3), nullable=False),
    Column("subtotal_minor", BigInteger, nullable=False),
    Column("tax_minor", BigInteger, nullable=False, server_default="0"),
    Column("total_minor", BigInteger, nullable=False),
    Column("status", String(16), nullable=False),
    Column("kind", String(32), nullable=False, server_default="cycle"),
    Column("overage_tokens", BigInteger, nullable=False, server_default="0"),
    _ts("reconciled_at", nullable=True, default_now=False),
    Column("approved_by", UUID(as_uuid=True), nullable=True),
    Column("provider_invoice_id", String(255), nullable=True),
    _ts("created_at"),
    CheckConstraint("status IN ('draft','approved','sent','paid','void')", name="status_valid"),
    CheckConstraint("kind IN ('cycle','subscription_start','proration')", name="kind_valid"),
)

chat_invoice_lines = Table(
    "chat_invoice_lines",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "invoice_id",
        UUID(as_uuid=True),
        ForeignKey("chat_invoices.invoice_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("kind", String(32), nullable=False),  # plan_fee, overage, credit
    Column("description", Text, nullable=False),
    Column("quantity", BigInteger, nullable=False),
    Column("unit_price_minor", BigInteger, nullable=True),
    Column("amount_minor", BigInteger, nullable=False),
    Column("breakdown", JSONB, nullable=True),
)

invoice_number_seq = Sequence("chat_invoice_number_seq", metadata=metadata)

chat_usage_alerts = Table(
    "chat_usage_alerts",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("org_id", UUID(as_uuid=True), nullable=False),
    Column("scope", String(64), nullable=False),  # e.g. plan_allowance, cap:<cap_id>, spend_limit
    Column("period_key", String(32), nullable=False),  # e.g. 2026-11 or 2026-11-22
    Column("threshold", Integer, nullable=False),  # 50 / 80 / 90 / 100
    _ts("created_at"),
    UniqueConstraint("org_id", "scope", "period_key", "threshold", name="uq_chat_usage_alerts_once"),
)

# --------------------------------------------------------------------------- model rollout (Phase 11)

chat_model_rollout = Table(
    "chat_model_rollout",
    metadata,
    Column("id", String(32), primary_key=True),  # single row: 'default'
    Column("production_model", String(128), nullable=False),
    Column("canary_model", String(128), nullable=True),
    Column("canary_percent", Integer, nullable=False, server_default="0"),
    Column("status", String(16), nullable=False, server_default="idle"),
    Column("note", Text, nullable=True),
    _ts("updated_at"),
    CheckConstraint("canary_percent >= 0 AND canary_percent <= 100", name="percent_valid"),
    CheckConstraint("status IN ('idle','canary','promoted','rolled_back')", name="status_valid"),
)

# --------------------------------------------------------------------------- audit log (Phase 12)

chat_audit_log = Table(
    "chat_audit_log",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    _ts("occurred_at"),
    Column("actor_user_id", UUID(as_uuid=True), nullable=False),
    Column("actor_org_id", UUID(as_uuid=True), nullable=False),
    Column("actor_roles", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("action", String(64), nullable=False),
    Column("target_org_id", UUID(as_uuid=True), nullable=True, index=True),
    Column("details", JSONB, nullable=True),
    Column("request_id", String(64), nullable=True),
)


# --------------------------------------------------------------------------- organisation data store
# Each organisation's own clients, campaigns and daily results, entered by hand or imported from files
# (chat_service/data/). Used by the "store" product adapter, so the chat reads them through the same tools
# as the product API. Every row is keyed by org_id; nothing is shared between organisations.

data_clients = Table(
    "data_clients",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("client_id", String(64), primary_key=True),
    Column("name", String(200), nullable=False),
    _ts("created_at"),
    _ts("updated_at"),
)

data_campaigns = Table(
    "data_campaigns",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("campaign_id", String(64), primary_key=True),
    Column("client_id", String(64), nullable=False),
    Column("name", String(200), nullable=False),
    Column("platform", String(32), nullable=False),
    Column("status", String(16), nullable=False, server_default="active"),
    Column("budget", Numeric(18, 2), nullable=True),
    Column("flight_start", Date, nullable=True),
    Column("flight_end", Date, nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
    CheckConstraint("status IN ('active','paused','ended')", name="status_valid"),
    CheckConstraint("budget IS NULL OR budget >= 0", name="budget_nonneg"),
    Index("ix_data_campaigns_org_client", "org_id", "client_id"),
)

data_daily = Table(
    "data_daily",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("campaign_id", String(64), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("impressions", BigInteger, nullable=False, server_default="0"),
    Column("clicks", BigInteger, nullable=False, server_default="0"),
    Column("spend", Numeric(18, 2), nullable=False, server_default="0"),
    Column("conversions", Numeric(18, 2), nullable=False, server_default="0"),
    Column("revenue", Numeric(18, 2), nullable=False, server_default="0"),
    Column("import_id", UUID(as_uuid=True), nullable=True),  # the import that last wrote this row, if any
    Column("extra", JSONB, nullable=True),  # every other column from the export: {field_key: value} (data_fields)
    # campaign = imported or entered at campaign level; rollup = added up from finer rows (data_detail), replaced by a
    # campaign-level import but never replacing one
    Column("source", String(8), nullable=False, server_default="campaign"),
    _ts("updated_at"),
    CheckConstraint(
        "impressions >= 0 AND clicks >= 0 AND spend >= 0 AND conversions >= 0 AND revenue >= 0",
        name="metrics_nonneg",
    ),
    Index("ix_data_daily_org_day", "org_id", "day"),
)

data_imports = Table(
    "data_imports",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("user_name", String(120), nullable=True),
    Column("filename", String(255), nullable=False),
    Column("status", String(16), nullable=False, server_default="preview"),
    Column("raw", JSONB, nullable=True),  # the parsed file ({header, rows, sheet}); cleared after import
    Column("mapping", JSONB, nullable=True),
    Column("summary", JSONB, nullable=True),  # last check report, or the import result
    _ts("created_at"),
    _ts("committed_at", nullable=True, default_now=False),
    CheckConstraint("status IN ('preview','imported','discarded')", name="status_valid"),
)

data_write_log = Table(
    "data_write_log",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("idempotency_key", String(128), primary_key=True),
    Column("result", JSONB, nullable=False),
    _ts("created_at"),
)


data_dashboards = Table(
    "data_dashboards",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("dashboard_id", UUID(as_uuid=True), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("filters", JSONB, nullable=False),  # {"range": {...}, "client_id": ...}: applies to every tile
    Column("tiles", JSONB, nullable=False),  # [{"id", "kind", "metric", "group", ...}] in display order
    Column("created_by", UUID(as_uuid=True), nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
)


# Rows below the campaign (ad group, keyword, device, age, …), each at its own level ("grain": its sorted dimension
# keys). A query reads one grain only, so a keyword report and a device report for the same day never add up twice.
data_detail = Table(
    "data_detail",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("campaign_id", String(64), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("grain", String(200), primary_key=True),  # e.g. "ad_group|keyword|match_type"
    Column("dims_key", String(32), primary_key=True),  # hash of dims
    Column("dims", JSONB, nullable=False),  # {"ad_group": "Brand", "keyword": "zest shoes", "match_type": "Exact"}
    Column("impressions", BigInteger, nullable=False, server_default="0"),
    Column("clicks", BigInteger, nullable=False, server_default="0"),
    Column("spend", Numeric(18, 2), nullable=False, server_default="0"),
    Column("conversions", Numeric(18, 2), nullable=False, server_default="0"),
    Column("revenue", Numeric(18, 2), nullable=False, server_default="0"),
    Column("extra", JSONB, nullable=True),
    Column("import_id", UUID(as_uuid=True), nullable=True),
    _ts("updated_at"),
    CheckConstraint(
        "impressions >= 0 AND clicks >= 0 AND spend >= 0 AND conversions >= 0 AND revenue >= 0",
        name="metrics_nonneg",
    ),
    Index("ix_data_detail_org_grain_day", "org_id", "grain", "day"),
)

data_fields = Table(
    "data_fields",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("field_key", String(64), primary_key=True),
    Column("label", String(200), nullable=False),
    Column("unit", String(8), nullable=False),  # money | count | number | percent | text
    Column("aggregation", String(16), nullable=False),  # sum | weighted_avg | avg | last | none
    Column("weight", String(16), nullable=True),  # weighted_avg: impressions | clicks | conversions | spend
    Column("platforms", JSONB, nullable=False),  # platforms whose rows carried it
    Column("aliases", JSONB, nullable=False),  # file headers seen for it
    Column("description", Text, nullable=True),
    Column("hidden", Boolean, nullable=False, server_default="false"),
    Column("is_dimension", Boolean, nullable=False, server_default="false"),  # a level or breakdown (keyword, device)
    _ts("created_at"),
    _ts("updated_at"),
    CheckConstraint("unit IN ('money','count','number','percent','text')", name="unit_valid"),
    CheckConstraint("aggregation IN ('sum','weighted_avg','avg','last','none')", name="aggregation_valid"),
)


# --------------------------------------------------------------------- user accounts (CHAT_AUTH_PROVIDER=accounts)

auth_orgs = Table(
    "auth_orgs",
    metadata,
    Column("org_id", UUID(as_uuid=True), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("join_code", String(16), nullable=False),  # shared by the agency's admin so people can ask to join
    Column("status", String(16), nullable=False, server_default="active"),
    _ts("created_at"),
    UniqueConstraint("join_code"),
    CheckConstraint("status IN ('active','suspended')", name="status_valid"),
)

auth_users = Table(
    "auth_users",
    metadata,
    Column("user_id", UUID(as_uuid=True), primary_key=True),
    Column("email", String(254), nullable=False),  # stored lower-case
    Column("name", String(120), nullable=False),
    Column("password_hash", String(255), nullable=True),  # scrypt; NULL = SSO only
    Column("password_allowed", Boolean, nullable=False, server_default="false"),  # may sign in with a password
    Column("must_change_password", Boolean, nullable=False, server_default="false"),  # set by an admin
    Column("is_staff", Boolean, nullable=False, server_default="false"),  # AgencyOS platform staff
    Column("status", String(16), nullable=False, server_default="active"),
    Column("failed_logins", Integer, nullable=False, server_default="0"),
    _ts("locked_until", nullable=True, default_now=False),
    _ts("last_login_at", nullable=True, default_now=False),
    _ts("created_at"),
    UniqueConstraint("email"),
    CheckConstraint("status IN ('active','disabled')", name="status_valid"),
)

auth_identities = Table(
    "auth_identities",
    metadata,
    Column("issuer", String(255), primary_key=True),  # the SSO provider
    Column("subject", String(255), primary_key=True),  # the person's ID at that provider
    Column("user_id", UUID(as_uuid=True), ForeignKey("auth_users.user_id", ondelete="CASCADE"), nullable=False),
    Column("email", String(254), nullable=True),
    _ts("created_at"),
    _ts("last_used_at", nullable=True, default_now=False),
    Index("ix_auth_identities_user", "user_id"),
)

auth_memberships = Table(
    "auth_memberships",
    metadata,
    Column("org_id", UUID(as_uuid=True), ForeignKey("auth_orgs.org_id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", UUID(as_uuid=True), ForeignKey("auth_users.user_id", ondelete="CASCADE"), primary_key=True),
    Column("role", String(16), nullable=False, server_default="member"),
    Column("status", String(16), nullable=False),  # pending = asked for access, waiting for an admin
    Column("client_ids", JSONB, nullable=True),  # NULL = every client; a list = only those clients
    Column("request_note", String(500), nullable=True),
    _ts("requested_at", nullable=True, default_now=False),
    Column("decided_by", UUID(as_uuid=True), nullable=True),
    _ts("decided_at", nullable=True, default_now=False),
    _ts("created_at"),
    CheckConstraint("role IN ('member','planner','org_admin')", name="role_valid"),
    CheckConstraint("status IN ('pending','active','rejected','removed')", name="status_valid"),
    Index("ix_auth_memberships_user", "user_id"),
)

auth_domains = Table(
    "auth_domains",
    metadata,
    Column("domain", String(253), primary_key=True),
    Column("org_id", UUID(as_uuid=True), ForeignKey("auth_orgs.org_id", ondelete="CASCADE"), nullable=False),
    Column("verified", Boolean, nullable=False, server_default="false"),  # only staff can verify, for now
    Column("verified_by", UUID(as_uuid=True), nullable=True),
    _ts("created_at"),
    Index("ix_auth_domains_org", "org_id"),
)

auth_sso = Table(
    "auth_sso",
    metadata,
    Column("org_id", UUID(as_uuid=True), ForeignKey("auth_orgs.org_id", ondelete="CASCADE"), primary_key=True),
    Column("provider", String(16), nullable=False),  # google | microsoft | oidc (Okta etc.) | saml (later)
    Column("issuer", String(255), nullable=True),
    Column("client_id", String(255), nullable=True),
    Column("client_secret", JSONB, nullable=True),  # encrypted with CHAT_DATA_ENCRYPTION_KEYS
    Column("tenant_id", String(64), nullable=True),  # Microsoft Entra: the agency's tenant
    Column("enforce", Boolean, nullable=False, server_default="false"),  # domain users must use SSO
    Column("enabled", Boolean, nullable=False, server_default="true"),
    _ts("updated_at"),
    CheckConstraint("provider IN ('google','microsoft','oidc','saml')", name="provider_valid"),
)

auth_sessions = Table(
    "auth_sessions",
    metadata,
    Column("token_hash", String(64), primary_key=True),  # sha256 of the cookie value; the value itself isn't kept
    Column("user_id", UUID(as_uuid=True), ForeignKey("auth_users.user_id", ondelete="CASCADE"), nullable=False),
    Column("method", String(16), nullable=False),  # password | sso
    _ts("created_at"),
    _ts("expires_at", default_now=False),
    _ts("last_seen_at"),
    Column("ip", String(64), nullable=True),
    Column("user_agent", String(255), nullable=True),
    Index("ix_auth_sessions_user", "user_id"),
)

auth_login_states = Table(
    "auth_login_states",
    metadata,
    Column("state", String(64), primary_key=True),  # one SSO sign-in in progress
    Column("connection", String(64), nullable=False),
    Column("nonce", String(64), nullable=False),
    Column("code_verifier", String(128), nullable=False),
    Column("return_to", String(255), nullable=True),
    _ts("expires_at", default_now=False),
)


# A link to an ad platform (Google Ads, Meta, …) that pulls an organisation's figures on a schedule.
data_connections = Table(
    "data_connections",
    metadata,
    Column("connection_id", UUID(as_uuid=True), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("platform", String(32), nullable=False),  # google_ads | meta | sample
    Column("name", String(200), nullable=False),  # who it was connected as, e.g. the Google account's email
    Column("status", String(16), nullable=False),  # setup | active | syncing | error | reconnect | paused
    Column("credentials", JSONB, nullable=True),  # tokens, encrypted with the data key; never sent to the browser
    Column("accounts", JSONB, nullable=False),  # chosen ad accounts: [{id, name, currency, timezone, client_name}]
    Column("settings", JSONB, nullable=False),  # {levels: [...], history_days, conversion_action, ...}
    Column("last_sync_at", DateTime(timezone=True), nullable=True),
    Column("last_success_at", DateTime(timezone=True), nullable=True),
    Column("synced_through", Date, nullable=True),  # the last day pulled successfully
    Column("last_error", Text, nullable=True),
    Column("sync_requested", Boolean, nullable=False, server_default="false"),
    Column("claimed_at", DateTime(timezone=True), nullable=True),  # a sync is running (stale after an hour)
    Column("created_by", UUID(as_uuid=True), nullable=True),
    _ts("created_at"),
    _ts("updated_at"),
)

data_sync_runs = Table(
    "data_sync_runs",
    metadata,
    Column("run_id", UUID(as_uuid=True), primary_key=True),
    Column("connection_id", UUID(as_uuid=True), nullable=False, index=True),
    Column("org_id", UUID(as_uuid=True), nullable=False),
    Column("kind", String(16), nullable=False),  # first | scheduled | manual
    Column("status", String(16), nullable=False),  # running | ok | error
    Column("date_from", Date, nullable=True),
    Column("date_to", Date, nullable=True),
    Column("summary", JSONB, nullable=True),  # rows per account and level
    Column("error", Text, nullable=True),
    _ts("started_at"),
    Column("finished_at", DateTime(timezone=True), nullable=True),
)

# A sign-in to an ad platform in progress: binds the platform's redirect back to the person and organisation.
data_connect_states = Table(
    "data_connect_states",
    metadata,
    Column("state", String(64), primary_key=True),
    Column("org_id", UUID(as_uuid=True), nullable=False),
    Column("user_id", UUID(as_uuid=True), nullable=False),
    Column("platform", String(32), nullable=False),
    Column("verifier", String(128), nullable=True),  # PKCE
    Column("redirect_uri", Text, nullable=False),
    _ts("created_at"),
)
