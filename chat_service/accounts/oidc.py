"""SSO with OpenID Connect: Google Workspace, Microsoft Entra ID, Okta and any other OIDC provider.

The browser is sent to the provider with a one-time ``state``, a ``nonce`` and a PKCE challenge; the provider sends it
back with a code, which we exchange for an ID token. The token's signature is checked against the provider's published
keys, and its issuer, audience, expiry and nonce are checked before anyone is signed in.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWK

GOOGLE_DISCOVERY = "https://accounts.google.com/.well-known/openid-configuration"
MICROSOFT_DISCOVERY = "https://login.microsoftonline.com/organizations/v2.0/.well-known/openid-configuration"
_ALGS = ["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"]
_CACHE_SECONDS = 3600


class SSOError(Exception):
    """A sign-in we refuse; the message is safe to show."""


@dataclass
class Connection:
    """One way to sign in with SSO: a platform-wide provider ("google", "microsoft") or an agency's own ("org:…")."""

    id: str
    label: str
    client_id: str
    client_secret: str = field(default="", repr=False)
    discovery_url: str | None = None
    issuer: str | None = None  # the exact issuer for an agency's own OIDC provider
    kind: str = "oidc"  # google | microsoft | oidc | dev
    org_id: uuid.UUID | None = None
    tenant_id: str | None = None  # Microsoft: only this tenant
    hosted_domains: list[str] | None = None  # Google Workspace: only these domains (the token's hd claim)
    # The built-in test provider answers in-process instead of over HTTP.
    authorize_endpoint: str | None = None
    exchange: Callable[[str, str, str], Awaitable[dict[str, Any]]] | None = None
    keys: Callable[[], dict[str, Any]] | None = None

    def issuer_ok(self, claims: dict[str, Any]) -> bool:
        iss = str(claims.get("iss", ""))
        if self.kind == "google":
            ok = iss in ("https://accounts.google.com", "accounts.google.com")
            return ok and (not self.hosted_domains or claims.get("hd") in self.hosted_domains)
        if self.kind == "microsoft":
            tid = str(claims.get("tid", ""))
            ok = bool(tid) and iss == f"https://login.microsoftonline.com/{tid}/v2.0"
            return ok and (not self.tenant_id or tid == self.tenant_id)
        return bool(self.issuer) and iss.rstrip("/") == str(self.issuer).rstrip("/")


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


class OIDCClient:
    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self.http = http or httpx.AsyncClient(timeout=10.0)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    async def _get_json(self, url: str, fresh: bool = False) -> dict[str, Any]:
        hit = self._cache.get(url)
        if hit and not fresh and time.monotonic() - hit[0] < _CACHE_SECONDS:
            return hit[1]
        try:
            resp = await self.http.get(url)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SSOError("The sign-in provider isn't reachable right now. Try again in a minute.") from exc
        self._cache[url] = (time.monotonic(), data)
        return data

    async def metadata(self, conn: Connection) -> dict[str, Any]:
        url = conn.discovery_url or f"{str(conn.issuer).rstrip('/')}/.well-known/openid-configuration"
        return await self._get_json(url)

    async def authorize_url(self, conn: Connection, redirect_uri: str, state: str, nonce: str, challenge: str) -> str:
        endpoint = conn.authorize_endpoint or (await self.metadata(conn))["authorization_endpoint"]
        params = {
            "response_type": "code",
            "client_id": conn.client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if conn.kind == "google" and conn.hosted_domains and len(conn.hosted_domains) == 1:
            params["hd"] = conn.hosted_domains[0]  # Google shows only that Workspace's accounts
        if conn.kind in ("google", "microsoft"):
            params["prompt"] = "select_account"
        return f"{endpoint}?{urlencode(params)}"

    async def finish(self, conn: Connection, code: str, verifier: str, redirect_uri: str, nonce: str) -> dict[str, Any]:
        """Exchange the code and return the checked ID token claims."""
        if conn.exchange is not None:
            tokens = await conn.exchange(code, verifier, redirect_uri)
            jwks = conn.keys() if conn.keys else {"keys": []}
            meta: dict[str, Any] = {}
        else:
            meta = await self.metadata(conn)
            try:
                resp = await self.http.post(
                    meta["token_endpoint"],
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": conn.client_id,
                        "client_secret": conn.client_secret,
                        "code_verifier": verifier,
                    },
                    headers={"Accept": "application/json"},
                )
            except httpx.HTTPError as exc:
                raise SSOError("The sign-in provider isn't reachable right now. Try again in a minute.") from exc
            if resp.status_code != 200:
                raise SSOError("The sign-in provider refused the sign-in. Try again, or ask your admin.")
            tokens = resp.json()
            jwks = await self._get_json(meta["jwks_uri"])
        id_token = tokens.get("id_token")
        if not id_token:
            raise SSOError("The sign-in provider didn't send an ID token.")
        try:
            kid = jwt.get_unverified_header(id_token).get("kid")
        except jwt.PyJWTError as exc:
            raise SSOError("The sign-in provider sent an unreadable token.") from exc
        key = _find_key(jwks, kid)
        if key is None and meta.get("jwks_uri"):
            key = _find_key(await self._get_json(meta["jwks_uri"], fresh=True), kid)  # keys rotated since cached
        if key is None:
            raise SSOError("The sign-in token wasn't signed with the provider's keys.")
        try:
            claims = jwt.decode(
                id_token,
                key=key.key,
                algorithms=_ALGS,
                audience=conn.client_id,
                options={"require": ["exp", "iat", "iss", "sub", "aud"], "verify_iss": False},
                leeway=60,
            )
        except jwt.PyJWTError as exc:
            raise SSOError("The sign-in token didn't pass our checks (expired or not for this site).") from exc
        if not conn.issuer_ok(claims):
            raise SSOError("This account isn't from the organisation this sign-in is set up for.")
        if claims.get("nonce") != nonce:
            raise SSOError("The sign-in didn't match the one we started. Try again.")
        return claims


def _find_key(jwks: dict[str, Any], kid: str | None) -> PyJWK | None:
    for k in jwks.get("keys", []):
        if kid is None or k.get("kid") == kid:
            try:
                return PyJWK(k)
            except jwt.PyJWTError:
                continue
    return None


def email_of(claims: dict[str, Any], kind: str) -> str | None:
    email = claims.get("email") or (claims.get("preferred_username") if kind == "microsoft" else None)
    return str(email).lower() if email and "@" in str(email) else None
