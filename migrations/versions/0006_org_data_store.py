"""organisation data store: clients, campaigns, daily results, file imports

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-24 09:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=nullable, server_default=sa.text("now()") if default_now else None
    )


def upgrade() -> None:
    op.create_table(
        "data_clients",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("org_id", "client_id", name=op.f("pk_data_clients")),
    )
    op.create_table(
        "data_campaigns",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", sa.String(length=64), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("budget", sa.Numeric(18, 2), nullable=True),
        sa.Column("flight_start", sa.Date(), nullable=True),
        sa.Column("flight_end", sa.Date(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("budget IS NULL OR budget >= 0", name=op.f("ck_data_campaigns_budget_nonneg")),
        sa.CheckConstraint("status IN ('active','paused','ended')", name=op.f("ck_data_campaigns_status_valid")),
        sa.PrimaryKeyConstraint("org_id", "campaign_id", name=op.f("pk_data_campaigns")),
    )
    op.create_index("ix_data_campaigns_org_client", "data_campaigns", ["org_id", "client_id"], unique=False)
    op.create_table(
        "data_daily",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", sa.String(length=64), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("impressions", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("clicks", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("spend", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("conversions", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("revenue", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("import_id", postgresql.UUID(as_uuid=True), nullable=True),
        _ts("updated_at"),
        sa.CheckConstraint(
            "impressions >= 0 AND clicks >= 0 AND spend >= 0 AND conversions >= 0 AND revenue >= 0",
            name=op.f("ck_data_daily_metrics_nonneg"),
        ),
        sa.PrimaryKeyConstraint("org_id", "campaign_id", "day", name=op.f("pk_data_daily")),
    )
    op.create_index("ix_data_daily_org_day", "data_daily", ["org_id", "day"], unique=False)
    op.create_table(
        "data_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_name", sa.String(length=120), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="preview", nullable=False),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        _ts("created_at"),
        _ts("committed_at", nullable=True, default_now=False),
        sa.CheckConstraint("status IN ('preview','imported','discarded')", name=op.f("ck_data_imports_status_valid")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_imports")),
    )
    op.create_index(op.f("ix_data_imports_org_id"), "data_imports", ["org_id"], unique=False)
    op.create_table(
        "data_write_log",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("org_id", "idempotency_key", name=op.f("pk_data_write_log")),
    )


def downgrade() -> None:
    op.drop_table("data_write_log")
    op.drop_index(op.f("ix_data_imports_org_id"), table_name="data_imports")
    op.drop_table("data_imports")
    op.drop_index("ix_data_daily_org_day", table_name="data_daily")
    op.drop_table("data_daily")
    op.drop_index("ix_data_campaigns_org_client", table_name="data_campaigns")
    op.drop_table("data_campaigns")
    op.drop_table("data_clients")
