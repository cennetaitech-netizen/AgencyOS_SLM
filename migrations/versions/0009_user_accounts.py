"""user accounts: agencies, users, SSO, memberships with access requests, sessions

Revision ID: 0009
Revises: 0007
Create Date: 2026-11-26 12:00:00

Built on a branch next to 0008 (extra fields). When both are merged, point ``down_revision`` at "0008".
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()


def _ts(name: str, nullable: bool = False, default_now: bool = True) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), nullable=nullable, server_default=sa.text("now()") if default_now else None
    )


def upgrade() -> None:
    op.create_table(
        "auth_orgs",
        sa.Column("org_id", UUID, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("join_code", sa.String(16), nullable=False),
        sa.UniqueConstraint("join_code", name=op.f("uq_auth_orgs_join_code")),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        _ts("created_at"),
        sa.CheckConstraint("status IN ('active','suspended')", name=op.f("ck_auth_orgs_status_valid")),
    )
    op.create_table(
        "auth_users",
        sa.Column("user_id", UUID, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.UniqueConstraint("email", name=op.f("uq_auth_users_email")),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("password_allowed", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("must_change_password", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("is_staff", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("failed_logins", sa.Integer, nullable=False, server_default="0"),
        _ts("locked_until", nullable=True, default_now=False),
        _ts("last_login_at", nullable=True, default_now=False),
        _ts("created_at"),
        sa.CheckConstraint("status IN ('active','disabled')", name=op.f("ck_auth_users_status_valid")),
    )
    op.create_table(
        "auth_identities",
        sa.Column("issuer", sa.String(255), primary_key=True),
        sa.Column("subject", sa.String(255), primary_key=True),
        sa.Column(
            "user_id",
            UUID,
            sa.ForeignKey("auth_users.user_id", ondelete="CASCADE", name=op.f("fk_auth_identities_user_id_auth_users")),
            nullable=False,
        ),
        sa.Column("email", sa.String(254), nullable=True),
        _ts("created_at"),
        _ts("last_used_at", nullable=True, default_now=False),
    )
    op.create_index("ix_auth_identities_user", "auth_identities", ["user_id"])
    op.create_table(
        "auth_memberships",
        sa.Column(
            "org_id",
            UUID,
            sa.ForeignKey("auth_orgs.org_id", ondelete="CASCADE", name=op.f("fk_auth_memberships_org_id_auth_orgs")),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            UUID,
            sa.ForeignKey(
                "auth_users.user_id", ondelete="CASCADE", name=op.f("fk_auth_memberships_user_id_auth_users")
            ),
            primary_key=True,
        ),
        sa.Column("role", sa.String(16), nullable=False, server_default="member"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("client_ids", JSONB, nullable=True),
        sa.Column("request_note", sa.String(500), nullable=True),
        _ts("requested_at", nullable=True, default_now=False),
        sa.Column("decided_by", UUID, nullable=True),
        _ts("decided_at", nullable=True, default_now=False),
        _ts("created_at"),
        sa.CheckConstraint("role IN ('member','planner','org_admin')", name=op.f("ck_auth_memberships_role_valid")),
        sa.CheckConstraint(
            "status IN ('pending','active','rejected','removed')", name=op.f("ck_auth_memberships_status_valid")
        ),
    )
    op.create_index("ix_auth_memberships_user", "auth_memberships", ["user_id"])
    op.create_table(
        "auth_domains",
        sa.Column("domain", sa.String(253), primary_key=True),
        sa.Column(
            "org_id",
            UUID,
            sa.ForeignKey("auth_orgs.org_id", ondelete="CASCADE", name=op.f("fk_auth_domains_org_id_auth_orgs")),
            nullable=False,
        ),
        sa.Column("verified", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("verified_by", UUID, nullable=True),
        _ts("created_at"),
    )
    op.create_index("ix_auth_domains_org", "auth_domains", ["org_id"])
    op.create_table(
        "auth_sso",
        sa.Column(
            "org_id",
            UUID,
            sa.ForeignKey("auth_orgs.org_id", ondelete="CASCADE", name=op.f("fk_auth_sso_org_id_auth_orgs")),
            primary_key=True,
        ),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("issuer", sa.String(255), nullable=True),
        sa.Column("client_id", sa.String(255), nullable=True),
        sa.Column("client_secret", JSONB, nullable=True),
        sa.Column("tenant_id", sa.String(64), nullable=True),
        sa.Column("enforce", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="true"),
        _ts("updated_at"),
        sa.CheckConstraint("provider IN ('google','microsoft','oidc','saml')", name=op.f("ck_auth_sso_provider_valid")),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            UUID,
            sa.ForeignKey("auth_users.user_id", ondelete="CASCADE", name=op.f("fk_auth_sessions_user_id_auth_users")),
            nullable=False,
        ),
        sa.Column("method", sa.String(16), nullable=False),
        _ts("created_at"),
        _ts("expires_at", default_now=False),
        _ts("last_seen_at"),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
    )
    op.create_index("ix_auth_sessions_user", "auth_sessions", ["user_id"])
    op.create_table(
        "auth_login_states",
        sa.Column("state", sa.String(64), primary_key=True),
        sa.Column("connection", sa.String(64), nullable=False),
        sa.Column("nonce", sa.String(64), nullable=False),
        sa.Column("code_verifier", sa.String(128), nullable=False),
        sa.Column("return_to", sa.String(255), nullable=True),
        _ts("expires_at", default_now=False),
    )


def downgrade() -> None:
    for table in (
        "auth_login_states",
        "auth_sessions",
        "auth_sso",
        "auth_domains",
        "auth_memberships",
        "auth_identities",
        "auth_users",
        "auth_orgs",
    ):
        op.drop_table(table)
