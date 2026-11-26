"""keep every column from an export: data_daily.extra and the field catalogue (data_fields)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-26 15:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()"))


def upgrade() -> None:
    op.add_column("data_daily", sa.Column("extra", postgresql.JSONB(), nullable=True))
    op.create_table(
        "data_fields",
        sa.Column("org_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("field_key", sa.String(64), primary_key=True),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("unit", sa.String(8), nullable=False),
        sa.Column("aggregation", sa.String(16), nullable=False),
        sa.Column("weight", sa.String(16), nullable=True),
        sa.Column("platforms", postgresql.JSONB(), nullable=False),
        sa.Column("aliases", postgresql.JSONB(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default="false"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint(
            "unit IN ('money','count','number','percent','text')", name=op.f("ck_data_fields_unit_valid")
        ),
        sa.CheckConstraint(
            "aggregation IN ('sum','weighted_avg','avg','last','none')", name=op.f("ck_data_fields_aggregation_valid")
        ),
    )


def downgrade() -> None:
    op.drop_table("data_fields")
    op.drop_column("data_daily", "extra")
