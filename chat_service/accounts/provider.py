"""Turn a signed-in browser session into a Principal for one agency (CHAT_AUTH_PROVIDER=accounts).

The session is an httpOnly cookie (or ``Authorization: Bearer aos_…`` for scripts). The agency comes from the
``X-Org-Id`` header, or is the person's only agency. Every request checks the membership is still active, so removing
someone takes effect at once. Requests that change something and carry the cookie must also send
``X-AOS-Request: 1``: a header other sites can't add, so a form on another site can't act as the user (CSRF).
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Request

from chat_service.accounts.store import ROLE_GRANTS, AccountStore, NotFound, User
from chat_service.config import Settings
from chat_service.principal import Principal

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
STAFF_ROLES = ("planner", "org_admin", "agencyos_staff")


def problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


class SessionAuthProvider:
    def __init__(self, store: AccountStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings

    def token(self, request: Request) -> tuple[str | None, bool]:
        header = request.headers.get("Authorization", "")
        if header.lower().startswith("bearer aos_"):
            return header[7:], False
        return request.cookies.get(self.settings.session_cookie), True

    async def user(self, request: Request) -> tuple[User, str]:
        token, from_cookie = self.token(request)
        if not token:
            raise problem(401, "signed_out", "Please sign in.")
        if from_cookie and request.method not in SAFE_METHODS and request.headers.get("X-AOS-Request") != "1":
            raise problem(403, "csrf", "Missing X-AOS-Request header.")
        user = await self.store.session_user(token)
        if user is None:
            raise problem(401, "signed_out", "Your session has ended. Please sign in again.")
        if user.status != "active":
            raise problem(403, "disabled", "This account has been switched off. Ask your agency's admin.")
        return user, token

    async def authenticate(self, request: Request) -> Principal:
        user, _ = await self.user(request)
        if user.must_change_password:
            raise problem(403, "password_change_required", "Choose a new password to continue.")
        org_header = request.headers.get("X-Org-Id")
        roles: tuple[str, ...] = ()
        m: dict | None = None
        if org_header:
            try:
                org_id = uuid.UUID(org_header)
            except ValueError:
                raise problem(400, "bad_org", "X-Org-Id is not a valid agency ID.") from None
            m = await self.store.membership(org_id, user.user_id)
            if m and m["status"] == "active" and m["org_status"] == "active":
                roles = ROLE_GRANTS[m["role"]]
            elif user.is_staff:
                try:
                    await self.store.get_org(org_id)
                except NotFound:
                    raise problem(404, "no_org", "That agency doesn't exist.") from None
            else:
                raise problem(403, "no_access", "You don't have access to this agency.")
        else:
            active = [m for m in await self.store.memberships(user.user_id) if m["status"] == "active"]
            if len(active) != 1:
                if active or user.is_staff:
                    raise problem(409, "choose_agency", "Choose which agency to work in.")
                raise problem(403, "no_access", "You don't have access to an agency yet.")
            org_id = uuid.UUID(active[0]["org_id"])
            roles = ROLE_GRANTS[active[0]["role"]]
            m = await self.store.membership(org_id, user.user_id)
        # An admin can limit a member or planner to some of the agency's clients; admins and staff see them all.
        clients = None
        if (
            m
            and m["status"] == "active"
            and m["role"] != "org_admin"
            and not user.is_staff
            and m["client_ids"] is not None
        ):
            clients = tuple(m["client_ids"])
        if user.is_staff:
            roles = tuple(dict.fromkeys((*roles, *STAFF_ROLES)))
        return Principal(user.user_id, org_id, user.name, roles or ("member",), client_ids=clients)
