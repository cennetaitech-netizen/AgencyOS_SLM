"""Sign-in (SSO and passwords), access requests, and the admin screens for people, agencies and SSO.

/auth/…               signing in and out, the signed-in person, their access requests (no agency needed)
/chat/team/members    an agency's people: approve or decline requests, add people, change roles, reset passwords
/chat/team/account   the agency's join code, email domains and SSO settings
/chat/admin/agencies  AgencyOS staff: create agencies and their first admin; verify domains
"""

from __future__ import annotations

import logging
import re
import secrets
import time
import uuid
from collections import deque
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from chat_service.accounts.oidc import GOOGLE_DISCOVERY, MICROSOFT_DISCOVERY, Connection, SSOError, email_of, pkce_pair
from chat_service.accounts.passwords import hash_password, password_problem, temporary_password, verify_password
from chat_service.accounts.provider import STAFF_ROLES, SessionAuthProvider, problem
from chat_service.accounts.store import (
    ROLE_LABELS,
    AccountError,
    AccountStore,
    NotFound,
    User,
    email_domain,
    normalise_email,
)
from chat_service.principal import Principal

log = logging.getLogger("chat_service.accounts")
Role = Literal["member", "planner", "org_admin"]
_TENANT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class PasswordBody(BaseModel):
    current: str | None = Field(default=None, max_length=200)
    new: str = Field(max_length=200)


class RequestBody(BaseModel):
    join_code: str | None = Field(default=None, max_length=32)
    org_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)


class NewMember(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(default="", max_length=120)
    role: Role = "member"
    password: str | None = Field(default=None, max_length=200)  # a first password the admin chooses
    generate_password: bool = False  # or let us make one; either way they must change it at first sign-in


class RoleBody(BaseModel):
    role: Role


class ClientsBody(BaseModel):
    # None = every client; a list = only those (client IDs from the Data tab)
    client_ids: list[str] | None = Field(default=None, max_length=500)


class ResetBody(BaseModel):
    password: str | None = Field(default=None, max_length=200)
    generate_password: bool = False


class DomainBody(BaseModel):
    domain: str = Field(max_length=253)


class SSOBody(BaseModel):
    provider: Literal["google", "microsoft", "oidc", "saml"]
    issuer: str | None = Field(default=None, max_length=255)
    client_id: str | None = Field(default=None, max_length=255)
    client_secret: str | None = Field(default=None, max_length=1000)  # blank keeps the saved one
    tenant_id: str | None = Field(default=None, max_length=64)
    enforce: bool = False
    enabled: bool = True


class NewAgency(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    admin_email: str | None = Field(default=None, max_length=254)
    admin_name: str | None = Field(default=None, max_length=120)


class _Limiter:
    """Password attempts per address: slows guessing across many accounts (each account also locks itself)."""

    def __init__(self, limit: int = 30, window: float = 600) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits.setdefault(key, deque())
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


def _safe_return(path: str | None) -> str:
    return path if path and path.startswith("/") and not path.startswith("//") and "\\" not in path else "/"


def register_account_routes(app: FastAPI, services, principal, require_role, audited) -> None:
    limiter = _Limiter()

    def store(svc) -> AccountStore:
        if svc.accounts is None:
            raise HTTPException(404, "user accounts are only used with CHAT_AUTH_PROVIDER=accounts")
        return svc.accounts

    def provider(svc) -> SessionAuthProvider:
        if not isinstance(svc.auth, SessionAuthProvider):
            raise HTTPException(404, "user accounts are only used with CHAT_AUTH_PROVIDER=accounts")
        return svc.auth

    def base_url(request: Request, svc) -> str:
        return (svc.settings.public_base_url or str(request.base_url)).rstrip("/")

    def redirect_uri(request: Request, svc) -> str:
        return f"{base_url(request, svc)}/auth/sso/callback"

    def set_session(resp: Response, request: Request, svc, token: str) -> None:
        secure = base_url(request, svc).startswith("https://")
        resp.set_cookie(
            svc.settings.session_cookie,
            token,
            max_age=svc.settings.session_days * 86400,
            httponly=True,
            secure=secure,
            samesite="lax",
            path="/",
        )

    async def start_session(resp: Response, request: Request, svc, user: User, method: str) -> None:
        await store(svc).login_succeeded(user.user_id)
        token = await store(svc).create_session(
            user.user_id,
            method,
            svc.settings.session_days,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
        )
        set_session(resp, request, svc, token)

    async def signed_in(request: Request, svc=Depends(services)) -> tuple[User, str]:
        if not isinstance(svc.auth, SessionAuthProvider):
            await svc.auth.authenticate(request)  # 401 without credentials, like every other route
        return await provider(svc).user(request)

    def platform_connections(svc, request: Request) -> list[dict[str, str]]:
        s = svc.settings
        out = []
        if s.google_client_id:
            out.append({"connection": "google", "label": "Continue with Google"})
        if s.microsoft_client_id:
            out.append({"connection": "microsoft", "label": "Continue with Microsoft"})
        if svc.dev_idp is not None:
            out.append({"connection": "dev", "label": "Test sign-in (pretend SSO)"})
        return out

    async def connection_for(svc, request: Request, conn_id: str) -> Connection:
        s = svc.settings
        if conn_id == "google" and s.google_client_id:
            return Connection(
                "google", "Google", s.google_client_id, s.google_client_secret, GOOGLE_DISCOVERY, kind="google"
            )
        if conn_id == "microsoft" and s.microsoft_client_id:
            return Connection(
                "microsoft",
                "Microsoft",
                s.microsoft_client_id,
                s.microsoft_client_secret,
                MICROSOFT_DISCOVERY,
                kind="microsoft",
            )
        if conn_id == "dev" and svc.dev_idp is not None:
            return svc.dev_idp.connection(f"{base_url(request, svc)}/dev-idp/authorize")
        if conn_id.startswith("org:"):
            try:
                org_id = uuid.UUID(conn_id[4:])
            except ValueError:
                raise SSOError("Unknown sign-in option.") from None
            sso = await store(svc).get_sso(org_id, with_secret=True)
            if not sso or not sso["enabled"]:
                raise SSOError("This agency's SSO isn't switched on.")
            domains = [d["domain"] for d in await store(svc).list_domains(org_id) if d["verified"]]
            secret = sso.get("client_secret") or ""
            if sso["provider"] == "google":
                return Connection(
                    conn_id,
                    "Google Workspace",
                    sso["client_id"] or s.google_client_id,
                    secret or s.google_client_secret,
                    GOOGLE_DISCOVERY,
                    kind="google",
                    org_id=org_id,
                    hosted_domains=domains or ["-"],
                )
            if sso["provider"] == "microsoft":
                return Connection(
                    conn_id,
                    "Microsoft Entra ID",
                    sso["client_id"] or s.microsoft_client_id,
                    secret or s.microsoft_client_secret,
                    f"https://login.microsoftonline.com/{sso['tenant_id']}/v2.0/.well-known/openid-configuration",
                    kind="microsoft",
                    org_id=org_id,
                    tenant_id=sso["tenant_id"],
                )
            if sso["provider"] == "oidc":
                return Connection(
                    conn_id, "SSO", sso["client_id"], secret, issuer=sso["issuer"], kind="oidc", org_id=org_id
                )
            raise SSOError("SAML sign-in isn't available yet.")
        raise SSOError("Unknown sign-in option.")

    async def email_trusted(svc, conn: Connection, claims: dict[str, Any], email: str) -> bool:
        """Whether the provider vouches for the email, so a sign-in may join an existing account with it."""
        if conn.kind == "dev":
            return True
        if conn.org_id is not None:
            verified = {d["domain"] for d in await store(svc).list_domains(conn.org_id) if d["verified"]}
            return email_domain(email) in verified and claims.get("email_verified") is not False
        if conn.kind == "google":
            return claims.get("email_verified") is True
        return False  # Microsoft's email claim can be set by any tenant's admin: never trusted on its own

    # ------------------------------------------------------------------ signing in

    @app.get("/auth/options")
    async def sign_in_options(request: Request, email: str | None = None, svc=Depends(services)):
        """How a person can sign in: platform SSO buttons, their agency's SSO (by email domain), passwords."""
        store(svc)  # 404 when user accounts are off: the web app then uses invite links
        out: dict[str, Any] = {"providers": platform_connections(svc, request), "password": True, "agency_sso": None}
        if email and "@" in email:
            match = await store(svc).sso_for_email(email.strip().lower())
            if match:
                org_id, sso = match
                org = await store(svc).get_org(org_id)
                out["agency_sso"] = {"connection": f"org:{org_id}", "label": f"Continue with {org['name']} SSO"}
                out["password"] = not sso["enforce"]
        return out

    @app.get("/auth/sso/start")
    async def sso_start(
        request: Request, connection: str, return_to: str | None = None, login_hint: str | None = None,
        svc=Depends(services),
    ):  # fmt: skip
        try:
            conn = await connection_for(svc, request, connection)
            state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
            verifier, challenge = pkce_pair()
            await store(svc).save_login_state(state, conn.id, nonce, verifier, _safe_return(return_to))
            url = await svc.oidc.authorize_url(conn, redirect_uri(request, svc), state, nonce, challenge)
        except SSOError as exc:
            return RedirectResponse(f"/?{urlencode({'signin_error': str(exc)})}", 303)
        if login_hint and "@" in login_hint:
            url += "&" + urlencode({"login_hint": login_hint[:254]})
        return RedirectResponse(url, 303)

    @app.get("/auth/sso/callback")
    async def sso_callback(
        request: Request, state: str = "", code: str = "", error: str | None = None, svc=Depends(services)
    ):
        def fail(message: str) -> RedirectResponse:
            return RedirectResponse(f"/?{urlencode({'signin_error': message})}", 303)

        st = await store(svc).take_login_state(state) if state else None
        if st is None:
            return fail("This sign-in link has expired or was already used. Please start again.")
        if error or not code:
            return fail("The sign-in was cancelled or refused by the provider.")
        try:
            conn = await connection_for(svc, request, st["connection"])
            claims = await svc.oidc.finish(conn, code, st["code_verifier"], redirect_uri(request, svc), st["nonce"])
        except SSOError as exc:
            return fail(str(exc))
        email = email_of(claims, conn.kind)
        if not email:
            return fail("The provider didn't share an email address. Ask your admin to allow the email scope.")
        accounts = store(svc)
        agency = await accounts.sso_for_email(email)
        if agency and agency[1]["enforce"] and conn.org_id != agency[0]:
            org = await accounts.get_org(agency[0])
            return fail(f"{org['name']} asks you to sign in with its own SSO. Use “Continue with {org['name']} SSO”.")
        user = await accounts.user_for_identity(str(claims["iss"]), str(claims["sub"]))
        if user is None:
            existing = await accounts.user_by_email(email)
            if existing is not None:
                if not await email_trusted(svc, conn, claims, email):
                    return fail(
                        "An account with this email already exists. Sign in the way you did before "
                        "(or with your agency's SSO)."
                    )
                user = existing
            else:
                user = await accounts.create_user(email, str(claims.get("name") or ""))
            await accounts.link_identity(user.user_id, str(claims["iss"]), str(claims["sub"]), email)
        if user.status != "active":
            return fail("This account has been switched off. Ask your agency's admin.")
        resp = RedirectResponse(_safe_return(st["return_to"]), 303)
        await start_session(resp, request, svc, user, "sso")
        log.info("sign_in method=sso connection=%s user=%s", conn.id, user.user_id)
        return resp

    @app.post("/auth/login")
    async def login(body: LoginBody, request: Request, svc=Depends(services)):
        ip = request.client.host if request.client else "?"
        if not limiter.allow(ip):
            raise problem(429, "slow_down", "Too many sign-in attempts. Wait a few minutes and try again.")
        wrong = problem(401, "wrong_password", "The email or password is wrong.")
        try:
            email = normalise_email(body.email)
        except AccountError:
            raise wrong from None
        accounts = store(svc)
        user = await accounts.user_by_email(email)
        if user is None:
            verify_password(body.password, None)  # same time as a real check
            raise wrong
        if user.locked_until and user.locked_until.timestamp() > time.time():
            minutes = max(1, int((user.locked_until.timestamp() - time.time()) // 60) + 1)
            raise problem(423, "locked", f"Too many wrong passwords. Try again in {minutes} minutes.")
        agency = await accounts.sso_for_email(email)
        if agency and agency[1]["enforce"] and not user.password_allowed:
            raise problem(403, "use_sso", "Your agency signs in with SSO. Use the SSO button.")
        if not verify_password(body.password, user.password_hash):
            await accounts.login_failed(user, svc.settings.login_lock_after, svc.settings.login_lock_minutes)
            raise wrong
        if user.status != "active":
            raise problem(403, "disabled", "This account has been switched off. Ask your agency's admin.")
        resp = JSONResponse({"must_change_password": user.must_change_password})
        await start_session(resp, request, svc, user, "password")
        log.info("sign_in method=password user=%s", user.user_id)
        return resp

    @app.post("/auth/logout")
    async def logout(request: Request, svc=Depends(services)):
        token, from_cookie = provider(svc).token(request)
        if from_cookie and request.headers.get("X-AOS-Request") != "1":
            raise problem(403, "csrf", "Missing X-AOS-Request header.")
        if token:
            await store(svc).end_session(token)
        resp = JSONResponse({"signed_out": True})
        resp.delete_cookie(svc.settings.session_cookie, path="/")
        return resp

    @app.get("/auth/me")
    async def me(who=Depends(signed_in), svc=Depends(services)):
        user, _ = who
        accounts = store(svc)
        memberships = await accounts.memberships(user.user_id)
        mine = {m["org_id"] for m in memberships}
        suggested = [o for o in await accounts.orgs_for_email(user.email) if o["org_id"] not in mine]
        return {
            "user": user.public(),
            "sso": bool(await accounts.identity_issuers(user.user_id)),
            "memberships": memberships,
            "suggested": suggested,
            "agencies": await accounts.list_orgs() if user.is_staff else None,
        }

    @app.post("/auth/password")
    async def change_password(body: PasswordBody, who=Depends(signed_in), svc=Depends(services)):
        user, token = who
        accounts = store(svc)
        if user.password_hash and not user.must_change_password:
            if not body.current or not verify_password(body.current, user.password_hash):
                raise problem(403, "wrong_password", "Your current password is wrong.")
        allowed = user.password_allowed
        if not allowed:
            agency = await accounts.sso_for_email(user.email)
            if agency and agency[1]["enforce"]:
                raise problem(403, "use_sso", "Your agency signs in with SSO, so you can't set a password.")
            allowed = True
        if user.password_hash and verify_password(body.new, user.password_hash):
            raise problem(422, "same_password", "Choose a password you haven't used here.")
        issue = password_problem(body.new, user.email)
        if issue:
            raise problem(422, "weak_password", issue)
        await accounts.set_password(user.user_id, hash_password(body.new), must_change=False, allowed=allowed)
        await accounts.end_all_sessions(user.user_id, keep=token)  # sign out everywhere else
        return {"changed": True}

    @app.post("/auth/requests", status_code=201)
    async def request_access(body: RequestBody, who=Depends(signed_in), svc=Depends(services)):
        """Ask to join an agency: with its join code, or one that owns the person's email domain."""
        user, _ = who
        accounts = store(svc)
        try:
            if body.join_code:
                org = await accounts.org_by_join_code(body.join_code)
            elif body.org_id:
                allowed = {o["org_id"]: o for o in await accounts.orgs_for_email(user.email)}
                org = allowed.get(str(body.org_id))
                if org is None:
                    raise AccountError("Ask your agency's admin for its join code.")
            else:
                raise AccountError("Enter your agency's join code.")
            result = await accounts.request_access(uuid.UUID(org["org_id"]), user.user_id, body.note)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except AccountError as exc:
            raise HTTPException(422, str(exc)) from exc
        log.info("access_requested org=%s user=%s", org["org_id"], user.user_id)  # TODO: email the agency's admins
        return {"org_id": org["org_id"], "name": org["name"], **result}

    @app.delete("/auth/requests/{org_id}", status_code=204)
    async def cancel_request(org_id: uuid.UUID, who=Depends(signed_in), svc=Depends(services)) -> None:
        await store(svc).cancel_request(org_id, who[0].user_id)

    # ------------------------------------------------------------------ an agency's people (its admins)

    admin = require_role("org_admin_role")

    def _errors(fn):
        import functools

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except NotFound as exc:
                raise HTTPException(404, str(exc)) from exc
            except AccountError as exc:
                raise HTTPException(422, str(exc)) from exc

        return wrapper

    async def can_reset(svc, target: uuid.UUID, p: Principal) -> bool:
        return p.has_role(svc.settings.staff_role) or await store(svc).only_in_org(target, p.org_id)

    def first_password(password: str | None, generate: bool, email: str) -> str | None:
        if password:
            issue = password_problem(password, email)
            if issue:
                raise AccountError(issue)
            return password
        return temporary_password() if generate else None

    @app.get("/chat/team/members")
    @_errors
    async def members(p: Principal = Depends(admin), svc=Depends(services)):
        accounts = store(svc)
        people = await accounts.list_members(p.org_id)
        for m in people:
            m["can_reset_password"] = m["user_id"] != str(p.user_id) and await can_reset(
                svc, uuid.UUID(m["user_id"]), p
            )
        return {"members": people, "roles": ROLE_LABELS}

    @app.post("/chat/team/members", status_code=201, dependencies=[audited("member_added", "self")])
    @_errors
    async def add_member(body: NewMember, p: Principal = Depends(admin), svc=Depends(services)):
        """Add someone directly. New people get a first password (bypassing SSO) if one is given or generated, and
        must change it when they first sign in; without one they sign in with SSO."""
        accounts = store(svc)
        email = normalise_email(body.email)
        user = await accounts.user_by_email(email)
        temp = None
        if user is None:
            temp = first_password(body.password, body.generate_password, email)
            user = await accounts.create_user(
                email,
                body.name or email.split("@")[0],
                hash_password(temp) if temp else None,
                password_allowed=temp is not None,
                must_change_password=temp is not None,
            )
        elif body.password or body.generate_password:
            raise AccountError(
                "This person already has an account; they keep their own password. Add them without one."
            )
        await accounts.set_member(p.org_id, user.user_id, status="active", role=body.role, by=p.user_id)
        out: dict[str, Any] = {"user_id": str(user.user_id), "email": user.email, "role": body.role}
        if temp and body.generate_password:
            out["temporary_password"] = temp  # shown once to the admin; never stored in readable form
        return out

    @app.post("/chat/team/members/{user_id}/approve", dependencies=[audited("access_approved", "self")])
    @_errors
    async def approve(user_id: uuid.UUID, body: RoleBody, p: Principal = Depends(admin), svc=Depends(services)):
        return await store(svc).set_member(
            p.org_id, user_id, status="active", role=body.role, by=p.user_id, require_pending=True
        )

    @app.post("/chat/team/members/{user_id}/reject", dependencies=[audited("access_rejected", "self")])
    @_errors
    async def reject(user_id: uuid.UUID, p: Principal = Depends(admin), svc=Depends(services)):
        return await store(svc).set_member(p.org_id, user_id, status="rejected", by=p.user_id, require_pending=True)

    @app.patch("/chat/team/members/{user_id}", dependencies=[audited("member_role_changed", "self")])
    @_errors
    async def change_role(user_id: uuid.UUID, body: RoleBody, p: Principal = Depends(admin), svc=Depends(services)):
        m = await store(svc).membership(p.org_id, user_id)
        if not m or m["status"] != "active":
            raise NotFound("not a member of this agency")
        return await store(svc).set_member(p.org_id, user_id, status="active", role=body.role, by=p.user_id)

    @app.put("/chat/team/members/{user_id}/clients", dependencies=[audited("member_clients_changed", "self")])
    @_errors
    async def set_clients(user_id: uuid.UUID, body: ClientsBody, p: Principal = Depends(admin), svc=Depends(services)):
        """Limit someone to some of the agency's clients: they then see only those clients' data, dashboards and chat
        answers, and can't import or change data."""
        chosen = None
        if body.client_ids is not None:
            known = {c["client_id"] for c in await svc.data.list_clients(p.org_id)}
            chosen = list(dict.fromkeys(body.client_ids))
            unknown = [c for c in chosen if c not in known]
            if unknown:
                raise AccountError(f"No such client: {', '.join(unknown[:3])}.")
            if not chosen:
                raise AccountError("Choose at least one client, or give access to every client.")
        return await store(svc).set_member_clients(p.org_id, user_id, chosen, p.user_id)

    @app.delete("/chat/team/members/{user_id}", dependencies=[audited("member_removed", "self")])
    @_errors
    async def remove_member(user_id: uuid.UUID, p: Principal = Depends(admin), svc=Depends(services)):
        m = await store(svc).membership(p.org_id, user_id)
        if not m or m["status"] != "active":
            raise NotFound("not a member of this agency")
        return await store(svc).set_member(p.org_id, user_id, status="removed", by=p.user_id)

    @app.post("/chat/team/members/{user_id}/password", dependencies=[audited("member_password_reset", "self")])
    @_errors
    async def reset_password(user_id: uuid.UUID, body: ResetBody, p: Principal = Depends(admin), svc=Depends(services)):
        accounts = store(svc)
        m = await accounts.membership(p.org_id, user_id)
        if not m or m["status"] != "active":
            raise NotFound("not a member of this agency")
        if user_id == p.user_id:
            raise AccountError("Change your own password from your profile.")
        if not await can_reset(svc, user_id, p):
            raise AccountError("This person also works with another agency, so only they (or AgencyOS) can reset it.")
        user = await accounts.get_user(user_id)
        assert user is not None
        temp = first_password(body.password, body.generate_password or not body.password, user.email)
        assert temp is not None
        await accounts.set_password(user_id, hash_password(temp), must_change=True, allowed=True)
        await accounts.end_all_sessions(user_id)
        return {"user_id": str(user_id), **({"temporary_password": temp} if not body.password else {})}

    # ------------------------------------------------------------------ the agency's sign-in settings

    @app.get("/chat/team/account")
    @_errors
    async def account(request: Request, p: Principal = Depends(admin), svc=Depends(services)):
        accounts = store(svc)
        return {
            **(await accounts.get_org(p.org_id)),
            "domains": await accounts.list_domains(p.org_id),
            "sso": await accounts.get_sso(p.org_id),
            "redirect_uri": redirect_uri(request, svc),
            "platform": {
                "google": bool(svc.settings.google_client_id),
                "microsoft": bool(svc.settings.microsoft_client_id),
            },
        }

    @app.post("/chat/team/account/join-code", dependencies=[audited("join_code_rotated", "self")])
    @_errors
    async def rotate_join_code(p: Principal = Depends(admin), svc=Depends(services)):
        return {"join_code": await store(svc).rotate_join_code(p.org_id)}

    @app.post("/chat/team/account/domains", status_code=201, dependencies=[audited("domain_added", "self")])
    @_errors
    async def add_domain(body: DomainBody, p: Principal = Depends(admin), svc=Depends(services)):
        return await store(svc).add_domain(p.org_id, body.domain)

    @app.delete(
        "/chat/team/account/domains/{domain}", status_code=204, dependencies=[audited("domain_removed", "self")]
    )
    @_errors
    async def remove_domain(domain: str, p: Principal = Depends(admin), svc=Depends(services)) -> None:
        await store(svc).remove_domain(p.org_id, domain.lower())

    @app.put("/chat/team/account/sso", dependencies=[audited("sso_updated", "self")])
    @_errors
    async def put_sso(body: SSOBody, p: Principal = Depends(admin), svc=Depends(services)):
        accounts = store(svc)
        current = await accounts.get_sso(p.org_id) or {}
        if body.provider == "saml":
            raise AccountError("SAML is coming next. Use OpenID Connect (Okta, Entra ID and Google all offer it).")
        values: dict[str, Any] = {
            "provider": body.provider,
            "issuer": (body.issuer or "").strip() or None,
            "client_id": (body.client_id or "").strip() or None,
            "tenant_id": (body.tenant_id or "").strip().lower() or None,
            "enforce": body.enforce,
            "enabled": body.enabled,
        }
        if body.client_secret:
            values["client_secret"] = body.client_secret.strip()
        has_secret = bool(body.client_secret) or current.get("has_secret", False)
        s = svc.settings
        if body.provider == "oidc":
            if not (values["issuer"] or "").startswith("https://"):
                raise AccountError("Enter the provider's issuer URL (https://…), e.g. https://acme.okta.com.")
            if not values["client_id"] or not has_secret:
                raise AccountError("Enter the client ID and client secret from your provider's app settings.")
        if body.provider == "microsoft":
            if not _TENANT.match(values["tenant_id"] or ""):
                raise AccountError("Enter your Microsoft Entra tenant ID (a GUID from the Entra admin centre).")
            if not values["client_id"] and not s.microsoft_client_id:
                raise AccountError("Enter the client ID and secret of your Entra app registration.")
        if body.provider == "google" and not values["client_id"] and not s.google_client_id:
            raise AccountError("Enter the client ID and secret of your Google OAuth client.")
        if values["client_id"] and body.provider in ("google", "microsoft") and not has_secret:
            raise AccountError("Enter the client secret for that client ID.")
        if body.enforce:
            verified = [d for d in await accounts.list_domains(p.org_id) if d["verified"]]
            if not verified or not body.enabled:
                raise AccountError("SSO can be required once it's switched on and at least one domain is verified.")
        return await accounts.put_sso(p.org_id, values)

    # ------------------------------------------------------------------ AgencyOS staff

    async def staff(request: Request, svc=Depends(services)) -> Principal:
        """Staff work across agencies, so these don't need an agency chosen (X-Org-Id)."""
        if not isinstance(svc.auth, SessionAuthProvider):
            p = await svc.auth.authenticate(request)
            if not p.has_role(svc.settings.staff_role):
                raise HTTPException(403, "insufficient role")
            return p
        user, _ = await provider(svc).user(request)
        if not user.is_staff or user.must_change_password:
            raise problem(403, "staff_only", "Only AgencyOS staff can do this.")
        return Principal(user.user_id, uuid.UUID(int=0), user.name, STAFF_ROLES)

    async def staff_audit(request: Request, p: Principal, svc, action: str, details: dict[str, Any]) -> None:
        await svc.audit.record(p, action, None, {"method": request.method, "path": request.url.path, **details})

    @app.get("/chat/admin/agencies")
    async def agencies(p: Principal = Depends(staff), svc=Depends(services)):
        return {"agencies": await store(svc).list_orgs()}

    @app.post("/chat/admin/agencies", status_code=201)
    @_errors
    async def create_agency(body: NewAgency, request: Request, p: Principal = Depends(staff), svc=Depends(services)):
        accounts = store(svc)
        org = await accounts.create_org(body.name)
        org_id = uuid.UUID(org["org_id"])
        await svc.orgs.upsert(org_id, chat_enabled=True)
        out: dict[str, Any] = {**org}
        if body.admin_email:
            email = normalise_email(body.admin_email)
            user = await accounts.user_by_email(email)
            if user is None:
                temp = temporary_password()
                user = await accounts.create_user(
                    email,
                    body.admin_name or "",
                    hash_password(temp),
                    password_allowed=True,
                    must_change_password=True,
                )
                out["temporary_password"] = temp
            await accounts.set_member(org_id, user.user_id, status="active", role="org_admin", by=p.user_id)
            out["admin"] = {"user_id": str(user.user_id), "email": user.email}
        await staff_audit(request, p, svc, "agency_created", {"org_id": org["org_id"], "name": org["name"]})
        return out

    @app.post("/chat/admin/domains/{domain}/verify")
    @_errors
    async def verify_domain(domain: str, request: Request, p: Principal = Depends(staff), svc=Depends(services)):
        await store(svc).verify_domain(domain, p.user_id)
        await staff_audit(request, p, svc, "domain_verified", {"domain": domain.lower()})
        return {"domain": domain.lower(), "verified": True}


__all__ = ["register_account_routes"]
