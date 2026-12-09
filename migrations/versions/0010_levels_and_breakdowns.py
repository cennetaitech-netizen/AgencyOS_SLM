"""levels and breakdowns below the campaign: data_detail, data_daily.source, data_fields.is_dimension

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09 10:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("data_daily", sa.Column("source", sa.String(8), nullable=False, server_default="campaign"))
    op.add_column("data_fields", sa.Column("is_dimension", sa.Boolean(), nullable=False, server_default="false"))
    op.create_table(
        "data_detail",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("campaign_id", sa.String(64), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("grain", sa.String(200), primary_key=True),
        sa.Column("dims_key", sa.String(32), primary_key=True),
        sa.Column("dims", postgresql.JSONB(), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("clicks", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("spend", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("conversions", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("revenue", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("extra", postgresql.JSONB(), nullable=True),
        sa.Column("import_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "impressions >= 0 AND clicks >= 0 AND spend >= 0 AND conversions >= 0 AND revenue >= 0",
            name=op.f("ck_data_detail_metrics_nonneg"),
        ),
    )
    op.create_index("ix_data_detail_org_grain_day", "data_detail", ["org_id", "grain", "day"])


def downgrade() -> None:
    op.drop_index("ix_data_detail_org_grain_day", table_name="data_detail")
    op.drop_table("data_detail")
    op.drop_column("data_fields", "is_dimension")
    op.drop_column("data_daily", "source")
