"""Agencies, users, SSO identities, memberships (with access requests), sessions and SSO settings."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.crypto import FieldCipher
from chat_service.db.schema import (
    auth_domains,
    auth_identities,
    auth_login_states,
    auth_memberships,
    auth_orgs,
    auth_sessions,
    auth_sso,
    auth_users,
)

ROLES = ("member", "planner", "org_admin")
ROLE_LABELS = {"member": "Member", "planner": "Planner", "org_admin": "Admin"}
# What each membership role can do (the role names the rest of the service checks).
ROLE_GRANTS = {"member": ("member",), "planner": ("planner",), "org_admin": ("planner", "org_admin")}
_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I
REREQUEST_AFTER = timedelta(days=1)


class AccountError(ValueError):
    """A request we refuse; the message is safe to show."""


class NotFound(AccountError):
    pass


@dataclass(frozen=True)
class User:
    user_id: uuid.UUID
    email: str
    name: str
    password_hash: str | None
    password_allowed: bool
    must_change_password: bool
    is_staff: bool
    status: str
    failed_logins: int
    locked_until: datetime | None
    last_login_at: datetime | None

    @classmethod
    def of(cls, row: Any) -> User:
        m = row._mapping
        return cls(**{k: m[k] for k in cls.__dataclass_fields__})

    def public(self) -> dict[str, Any]:
        return {
            "user_id": str(self.user_id),
            "email": self.email,
            "name": self.name,
            "is_staff": self.is_staff,
            "must_change_password": self.must_change_password,
            "has_password": self.password_hash is not None,
        }


def normalise_email(email: str) -> str:
    e = (email or "").strip().lower()
    if "@" not in e or e.startswith("@") or e.endswith("@") or len(e) > 254 or " " in e:
        raise AccountError("Enter a valid email address.")
    return e


def email_domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].lower()


def _code() -> str:
    return "".join(secrets.choice(_CODE_CHARS) for _ in range(8))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


class AccountStore:
    def __init__(self, db: AsyncEngine, cipher: FieldCipher | None = None) -> None:
        self.db = db
        self.cipher = cipher or FieldCipher(None)

    # ------------------------------------------------------------------ agencies

    async def create_org(self, name: str, org_id: uuid.UUID | None = None) -> dict[str, Any]:
        name = " ".join((name or "").split())
        if not name or len(name) > 120:
            raise AccountError("Give the agency a name (at most 120 characters).")
        org_id = org_id or uuid.uuid4()
        for _ in range(5):
            try:
                async with self.db.begin() as conn:
                    await conn.execute(auth_orgs.insert().values(org_id=org_id, name=name, join_code=_code()))
                return await self.get_org(org_id)
            except IntegrityError as exc:
                if "join_code" not in str(exc.orig):
                    raise AccountError("That agency already exists.") from exc
        raise AccountError("Couldn't create a join code; try again.")  # pragma: no cover

    async def get_org(self, org_id: uuid.UUID) -> dict[str, Any]:
        async with self.db.connect() as conn:
            row = (await conn.execute(select(auth_orgs).where(auth_orgs.c.org_id == org_id))).first()
        if row is None:
            raise NotFound("agency not found")
        return {"org_id": str(row.org_id), "name": row.name, "join_code": row.join_code, "status": row.status}

    async def list_orgs(self) -> list[dict[str, Any]]:
        m = auth_memberships.c
        active = select(m.org_id, func.count().label("n")).where(m.status == "active").group_by(m.org_id).subquery()
        async with self.db.connect() as conn:
            rows = (
                await conn.execute(
                    select(auth_orgs, func.coalesce(active.c.n, 0).label("members"))
                    .select_from(auth_orgs.outerjoin(active, active.c.org_id == auth_orgs.c.org_id))
                    .order_by(auth_orgs.c.name)
                )
            ).all()
        return [{"org_id": str(r.org_id), "name": r.name, "status": r.status, "members": r.members} for r in rows]

    async def org_by_join_code(self, code: str) -> dict[str, Any]:
        code = "".join((code or "").upper().split()).replace("-", "")
        async with self.db.connect() as conn:
            row = (
                await conn.execute(
                    select(auth_orgs).where(and_(auth_orgs.c.join_code == code, auth_orgs.c.status == "active"))
                )
            ).first()
        if row is None:
            raise NotFound("No agency has that join code. Check it with your agency's admin.")
        return {"org_id": str(row.org_id), "name": row.name}

    async def rotate_join_code(self, org_id: uuid.UUID) -> str:
        code = _code()
        async with self.db.begin() as conn:
            await conn.execute(update(auth_orgs).where(auth_orgs.c.org_id == org_id).values(join_code=code))
        return code

    # ------------------------------------------------------------------ email domains

    async def list_domains(self, org_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(auth_domains).where(auth_domains.c.org_id == org_id).order_by(auth_domains.c.domain)
            )
            return [{"domain": r.domain, "verified": r.verified} for r in rows]

    async def add_domain(self, org_id: uuid.UUID, domain: str) -> dict[str, Any]:
        d = (domain or "").strip().lower().lstrip("@")
        if "." not in d or len(d) > 253 or any(c in d for c in " /:@"):
            raise AccountError("Enter a domain such as acme.com.")
        if d in PUBLIC_EMAIL_DOMAINS:
            raise AccountError(f"{d} is a public email service; only an agency's own domain can be added.")
        try:
            async with self.db.begin() as conn:
                await conn.execute(auth_domains.insert().values(domain=d, org_id=org_id))
        except IntegrityError as exc:
            raise AccountError("That domain already belongs to an agency.") from exc
        return {"domain": d, "verified": False}

    async def verify_domain(self, domain: str, by: uuid.UUID) -> None:
        async with self.db.begin() as conn:
            res = await conn.execute(
                update(auth_domains)
                .where(auth_domains.c.domain == domain.lower())
                .values(verified=True, verified_by=by)
            )
        if not res.rowcount:
            raise NotFound("domain not found")

    async def remove_domain(self, org_id: uuid.UUID, domain: str) -> None:
        async with self.db.begin() as conn:
            await conn.execute(
                delete(auth_domains).where(and_(auth_domains.c.org_id == org_id, auth_domains.c.domain == domain))
            )

    async def orgs_for_email(self, email: str) -> list[dict[str, Any]]:
        """Agencies that own the email's domain (verified only): the ones a person can ask to join without a code."""
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(auth_orgs.c.org_id, auth_orgs.c.name)
                .select_from(auth_domains.join(auth_orgs, auth_orgs.c.org_id == auth_domains.c.org_id))
                .where(
                    and_(
                        auth_domains.c.domain == email_domain(email),
                        auth_domains.c.verified.is_(True),
                        auth_orgs.c.status == "active",
                    )
                )
            )
            return [{"org_id": str(r.org_id), "name": r.name} for r in rows]

    # ------------------------------------------------------------------ users

    async def get_user(self, user_id: uuid.UUID) -> User | None:
        async with self.db.connect() as conn:
            row = (await conn.execute(select(auth_users).where(auth_users.c.user_id == user_id))).first()
        return User.of(row) if row else None

    async def user_by_email(self, email: str) -> User | None:
        async with self.db.connect() as conn:
            row = (await conn.execute(select(auth_users).where(auth_users.c.email == email.lower()))).first()
        return User.of(row) if row else None

    async def create_user(
        self,
        email: str,
        name: str,
        password_hash: str | None = None,
        *,
        password_allowed: bool = False,
        must_change_password: bool = False,
        is_staff: bool = False,
    ) -> User:
        email = normalise_email(email)
        name = " ".join((name or "").split())[:120] or email.split("@")[0]
        try:
            async with self.db.begin() as conn:
                row = (
                    await conn.execute(
                        auth_users.insert()
                        .values(
                            user_id=uuid.uuid4(),
                            email=email,
                            name=name,
                            password_hash=password_hash,
                            password_allowed=password_allowed,
                            must_change_password=must_change_password,
                            is_staff=is_staff,
                        )
                        .returning(*auth_users.c)
                    )
                ).one()
        except IntegrityError as exc:
            raise AccountError("Someone with that email already has an account.") from exc
        return User.of(row)

    async def set_password(self, user_id: uuid.UUID, password_hash: str, *, must_change: bool, allowed: bool) -> None:
        async with self.db.begin() as conn:
            await conn.execute(
                update(auth_users)
                .where(auth_users.c.user_id == user_id)
                .values(
                    password_hash=password_hash,
                    must_change_password=must_change,
                    password_allowed=allowed,
                    failed_logins=0,
                    locked_until=None,
                )
            )

    async def login_failed(self, user: User, lock_after: int, lock_minutes: int) -> None:
        fails = user.failed_logins + 1
        values: dict[str, Any] = {"failed_logins": fails}
        if fails >= lock_after:
            values = {"failed_logins": 0, "locked_until": datetime.now(UTC) + timedelta(minutes=lock_minutes)}
        async with self.db.begin() as conn:
            await conn.execute(update(auth_users).where(auth_users.c.user_id == user.user_id).values(**values))

    async def login_succeeded(self, user_id: uuid.UUID) -> None:
        async with self.db.begin() as conn:
            await conn.execute(
                update(auth_users)
                .where(auth_users.c.user_id == user_id)
                .values(failed_logins=0, locked_until=None, last_login_at=func.now())
            )

    async def set_user_status(self, user_id: uuid.UUID, status: str) -> None:
        async with self.db.begin() as conn:
            await conn.execute(update(auth_users).where(auth_users.c.user_id == user_id).values(status=status))

    # ------------------------------------------------------------------ SSO identities

    async def user_for_identity(self, issuer: str, subject: str) -> User | None:
        async with self.db.begin() as conn:
            row = (
                await conn.execute(
                    select(auth_users)
                    .select_from(auth_identities.join(auth_users, auth_users.c.user_id == auth_identities.c.user_id))
                    .where(and_(auth_identities.c.issuer == issuer, auth_identities.c.subject == subject))
                )
            ).first()
            if row is not None:
                await conn.execute(
                    update(auth_identities)
                    .where(and_(auth_identities.c.issuer == issuer, auth_identities.c.subject == subject))
                    .values(last_used_at=func.now())
                )
        return User.of(row) if row else None

    async def link_identity(self, user_id: uuid.UUID, issuer: str, subject: str, email: str | None) -> None:
        async with self.db.begin() as conn:
            await conn.execute(
                pg_insert(auth_identities)
                .values(issuer=issuer, subject=subject, user_id=user_id, email=email, last_used_at=func.now())
                .on_conflict_do_nothing()
            )

    async def identity_issuers(self, user_id: uuid.UUID) -> list[str]:
        async with self.db.connect() as conn:
            rows = await conn.execute(select(auth_identities.c.issuer).where(auth_identities.c.user_id == user_id))
            return [r.issuer for r in rows]

    # ------------------------------------------------------------------ memberships and access requests

    async def memberships(self, user_id: uuid.UUID) -> list[dict[str, Any]]:
        m = auth_memberships.c
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(m.org_id, m.role, m.status, m.requested_at, m.decided_at, auth_orgs.c.name)
                .select_from(auth_memberships.join(auth_orgs, auth_orgs.c.org_id == m.org_id))
                .where(and_(m.user_id == user_id, m.status.in_(("active", "pending", "rejected"))))
                .order_by(auth_orgs.c.name)
            )
            return [
                {
                    "org_id": str(r.org_id),
                    "name": r.name,
                    "role": r.role,
                    "status": r.status,
                    "requested_at": _iso(r.requested_at),
                    "decided_at": _iso(r.decided_at),
                }
                for r in rows
            ]

    async def membership(self, org_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any] | None:
        m = auth_memberships.c
        async with self.db.connect() as conn:
            row = (
                await conn.execute(
                    select(auth_memberships, auth_orgs.c.status.label("org_status"))
                    .select_from(auth_memberships.join(auth_orgs, auth_orgs.c.org_id == m.org_id))
                    .where(and_(m.org_id == org_id, m.user_id == user_id))
                )
            ).first()
        return dict(row._mapping) if row else None

    async def request_access(self, org_id: uuid.UUID, user_id: uuid.UUID, note: str | None) -> dict[str, Any]:
        current = await self.membership(org_id, user_id)
        now = datetime.now(UTC)
        if current:
            if current["status"] == "active":
                raise AccountError("You already have access to this agency.")
            if current["status"] == "pending":
                return {"status": "pending"}
            decided = current["decided_at"]
            if current["status"] == "rejected" and decided and now - decided < REREQUEST_AFTER:
                raise AccountError("Your last request was declined. You can ask again tomorrow, or contact the admin.")
        values = {
            "status": "pending",
            "role": "member",
            "request_note": (note or "").strip()[:500] or None,
            "requested_at": now,
            "decided_by": None,
            "decided_at": None,
        }
        async with self.db.begin() as conn:
            await conn.execute(
                pg_insert(auth_memberships)
                .values(org_id=org_id, user_id=user_id, **values)
                .on_conflict_do_update(index_elements=["org_id", "user_id"], set_=values)
            )
        return {"status": "pending"}

    async def cancel_request(self, org_id: uuid.UUID, user_id: uuid.UUID) -> None:
        m = auth_memberships.c
        async with self.db.begin() as conn:
            await conn.execute(
                delete(auth_memberships).where(and_(m.org_id == org_id, m.user_id == user_id, m.status == "pending"))
            )

    async def list_members(self, org_id: uuid.UUID) -> list[dict[str, Any]]:
        m, u = auth_memberships.c, auth_users.c
        sso_users = select(auth_identities.c.user_id).distinct().subquery()
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(
                    m.user_id,
                    m.role,
                    m.status,
                    m.request_note,
                    m.requested_at,
                    m.decided_at,
                    m.client_ids,
                    u.email,
                    u.name,
                    u.last_login_at,
                    u.password_allowed,
                    u.status.label("user_status"),
                    sso_users.c.user_id.label("has_sso"),
                )
                .select_from(
                    auth_memberships.join(auth_users, u.user_id == m.user_id).outerjoin(
                        sso_users, sso_users.c.user_id == m.user_id
                    )
                )
                .where(and_(m.org_id == org_id, m.status.in_(("active", "pending"))))
                .order_by(m.status.desc(), u.name)  # pending first
            )
            return [
                {
                    "user_id": str(r.user_id),
                    "email": r.email,
                    "name": r.name,
                    "role": r.role,
                    "status": r.status,
                    "request_note": r.request_note,
                    "requested_at": _iso(r.requested_at),
                    "last_login_at": _iso(r.last_login_at),
                    "sign_in": [x for x, on in (("sso", r.has_sso), ("password", r.password_allowed)) if on],
                    "disabled": r.user_status != "active",
                    "client_ids": r.client_ids,
                }
                for r in rows
            ]

    async def _admins(self, conn, org_id: uuid.UUID) -> set[uuid.UUID]:
        m = auth_memberships.c
        rows = await conn.execute(
            select(m.user_id).where(and_(m.org_id == org_id, m.role == "org_admin", m.status == "active"))
        )
        return {r.user_id for r in rows}

    async def set_member(
        self,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        status: str,
        role: str | None = None,
        by: uuid.UUID | None = None,
        require_pending: bool = False,
    ) -> dict[str, Any]:
        """Approve or reject a request, add someone, change their role or remove them. An agency always keeps at
        least one admin."""
        if role is not None and role not in ROLES:
            raise AccountError("Choose member, planner or admin.")
        m = auth_memberships.c
        async with self.db.begin() as conn:
            cur = (
                await conn.execute(
                    select(auth_memberships).where(and_(m.org_id == org_id, m.user_id == user_id)).with_for_update()
                )
            ).first()
            if cur is None and require_pending:
                raise NotFound("no request from this person")
            if require_pending and cur.status != "pending":
                raise AccountError("This request has already been answered.")
            admins = await self._admins(conn, org_id)
            losing_admin = user_id in admins and (status != "active" or (role is not None and role != "org_admin"))
            if losing_admin and len(admins) == 1:
                raise AccountError("An agency needs at least one admin. Make someone else an admin first.")
            values: dict[str, Any] = {"status": status, "decided_by": by, "decided_at": func.now()}
            if role is not None:
                values["role"] = role
            await conn.execute(
                pg_insert(auth_memberships)
                .values(org_id=org_id, user_id=user_id, **{"role": "member", **values})
                .on_conflict_do_update(index_elements=["org_id", "user_id"], set_=values)
            )
        return {"user_id": str(user_id), "status": status, **({"role": role} if role else {})}

    async def set_member_clients(
        self, org_id: uuid.UUID, user_id: uuid.UUID, client_ids: list[str] | None, by: uuid.UUID
    ) -> dict[str, Any]:
        """Limit a member or planner to some of the agency's clients (None = every client). Admins see them all."""
        m = auth_memberships.c
        async with self.db.begin() as conn:
            cur = (
                await conn.execute(
                    select(m.role, m.status).where(and_(m.org_id == org_id, m.user_id == user_id)).with_for_update()
                )
            ).first()
            if cur is None or cur.status != "active":
                raise NotFound("not a member of this agency")
            if cur.role == "org_admin" and client_ids is not None:
                raise AccountError("Admins see every client. Make them a member or planner first.")
            await conn.execute(
                update(auth_memberships)
                .where(and_(m.org_id == org_id, m.user_id == user_id))
                .values(client_ids=client_ids, decided_by=by, decided_at=func.now())
            )
        return {"user_id": str(user_id), "client_ids": client_ids}

    async def only_in_org(self, user_id: uuid.UUID, org_id: uuid.UUID) -> bool:
        """True when the person belongs to no other agency: only then may this agency's admin reset their password
        (an admin of one agency must not be able to take over someone who also works for another)."""
        m = auth_memberships.c
        async with self.db.connect() as conn:
            other = await conn.scalar(
                select(func.count())
                .select_from(auth_memberships)
                .where(and_(m.user_id == user_id, m.org_id != org_id, m.status.in_(("active", "pending"))))
            )
        return not other

    # ------------------------------------------------------------------ sessions

    async def create_session(
        self, user_id: uuid.UUID, method: str, days: int, ip: str | None, user_agent: str | None
    ) -> str:
        token = "aos_" + secrets.token_urlsafe(32)
        async with self.db.begin() as conn:
            await conn.execute(
                auth_sessions.insert().values(
                    token_hash=_hash_token(token),
                    user_id=user_id,
                    method=method,
                    expires_at=datetime.now(UTC) + timedelta(days=days),
                    ip=(ip or "")[:64] or None,
                    user_agent=(user_agent or "")[:255] or None,
                )
            )
        return token

    async def session_user(self, token: str) -> User | None:
        s = auth_sessions.c
        h = _hash_token(token)
        async with self.db.connect() as conn:
            row = (
                await conn.execute(
                    select(auth_users, s.last_seen_at)
                    .select_from(auth_sessions.join(auth_users, auth_users.c.user_id == s.user_id))
                    .where(and_(s.token_hash == h, s.expires_at > func.now()))
                )
            ).first()
        if row is None:
            return None
        if datetime.now(UTC) - row.last_seen_at > timedelta(minutes=5):
            async with self.db.begin() as conn:
                await conn.execute(update(auth_sessions).where(s.token_hash == h).values(last_seen_at=func.now()))
        return User.of(row)

    async def end_session(self, token: str) -> None:
        async with self.db.begin() as conn:
            await conn.execute(delete(auth_sessions).where(auth_sessions.c.token_hash == _hash_token(token)))

    async def end_all_sessions(self, user_id: uuid.UUID, keep: str | None = None) -> None:
        cond = auth_sessions.c.user_id == user_id
        if keep:
            cond = and_(cond, auth_sessions.c.token_hash != _hash_token(keep))
        async with self.db.begin() as conn:
            await conn.execute(delete(auth_sessions).where(cond))

    # ------------------------------------------------------------------ SSO settings and sign-ins in progress

    async def get_sso(self, org_id: uuid.UUID, with_secret: bool = False) -> dict[str, Any] | None:
        async with self.db.connect() as conn:
            row = (await conn.execute(select(auth_sso).where(auth_sso.c.org_id == org_id))).first()
        if row is None:
            return None
        out = {
            "provider": row.provider,
            "issuer": row.issuer,
            "client_id": row.client_id,
            "tenant_id": row.tenant_id,
            "enforce": row.enforce,
            "enabled": row.enabled,
            "has_secret": row.client_secret is not None,
        }
        if with_secret and row.client_secret is not None:
            out["client_secret"] = self.cipher.decrypt_json(row.client_secret)
        return out

    async def put_sso(self, org_id: uuid.UUID, values: dict[str, Any]) -> dict[str, Any]:
        values = dict(values)
        if "client_secret" in values:
            secret = values.pop("client_secret")
            if secret:
                values["client_secret"] = self.cipher.encrypt_json(secret)
        async with self.db.begin() as conn:
            await conn.execute(
                pg_insert(auth_sso)
                .values(org_id=org_id, **values)
                .on_conflict_do_update(index_elements=["org_id"], set_={**values, "updated_at": func.now()})
            )
        return await self.get_sso(org_id)  # type: ignore[return-value]

    async def sso_for_email(self, email: str) -> tuple[uuid.UUID, dict[str, Any]] | None:
        """The agency SSO that handles this email's domain (verified domain, SSO switched on), if any."""
        async with self.db.connect() as conn:
            org_id = await conn.scalar(
                select(auth_domains.c.org_id).where(
                    and_(auth_domains.c.domain == email_domain(email), auth_domains.c.verified.is_(True))
                )
            )
        if org_id is None:
            return None
        sso = await self.get_sso(org_id)
        return (org_id, sso) if sso and sso["enabled"] else None

    async def save_login_state(self, state: str, connection: str, nonce: str, verifier: str, return_to: str) -> None:
        async with self.db.begin() as conn:
            await conn.execute(delete(auth_login_states).where(auth_login_states.c.expires_at < func.now()))
            await conn.execute(
                auth_login_states.insert().values(
                    state=state,
                    connection=connection,
                    nonce=nonce,
                    code_verifier=verifier,
                    return_to=return_to,
                    expires_at=datetime.now(UTC) + timedelta(minutes=10),
                )
            )

    async def take_login_state(self, state: str) -> dict[str, Any] | None:
        """Each sign-in attempt's state can be used once, within ten minutes."""
        async with self.db.begin() as conn:
            row = (
                await conn.execute(
                    delete(auth_login_states)
                    .where(and_(auth_login_states.c.state == state, auth_login_states.c.expires_at > func.now()))
                    .returning(*auth_login_states.c)
                )
            ).first()
        return dict(row._mapping) if row else None


# Email services anyone can sign up to: never an agency's own domain.
PUBLIC_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "yahoo.com",
    "yahoo.co.in",
    "icloud.com",
    "me.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "rediffmail.com",
    "zoho.com",
    "gmx.com",
    "mail.com",
}
