"""A pretend SSO provider for trying sign-in locally (CHAT_DEV_IDP=true, dev and test environments only).

It asks for any email and name and signs you in as that person, through the same code paths as a real provider:
a code, a signed ID token, PKCE and the nonce. Never enabled in production (the app refuses to start).
"""

from __future__ import annotations

import base64
import hashlib
import html
import secrets
import time
from typing import Any
from urllib.parse import parse_qs, urlencode

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from chat_service.accounts.oidc import Connection

ISSUER = "https://dev-idp.agencyos.local"
CLIENT_ID = "agencyos-dev"


class DevIdP:
    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self._kid = secrets.token_hex(4)
        self._codes: dict[str, dict[str, Any]] = {}

    def keys(self) -> dict[str, Any]:
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key(), as_dict=True)
        return {"keys": [{**jwk, "kid": self._kid, "alg": "RS256", "use": "sig"}]}

    def connection(self, authorize_endpoint: str) -> Connection:
        return Connection(
            id="dev",
            label="Test sign-in (pretend SSO)",
            client_id=CLIENT_ID,
            issuer=ISSUER,
            kind="dev",
            authorize_endpoint=authorize_endpoint,
            exchange=self.exchange,
            keys=self.keys,
        )

    def issue_code(self, email: str, name: str, nonce: str, challenge: str, redirect_uri: str) -> str:
        code = secrets.token_urlsafe(24)
        self._codes[code] = {
            "email": email,
            "name": name,
            "nonce": nonce,
            "challenge": challenge,
            "redirect_uri": redirect_uri,
            "exp": time.time() + 120,
        }
        return code

    async def exchange(self, code: str, verifier: str, redirect_uri: str) -> dict[str, Any]:
        c = self._codes.pop(code, None)
        if c is None or c["exp"] < time.time() or c["redirect_uri"] != redirect_uri:
            return {}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if challenge != c["challenge"]:
            return {}
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": hashlib.sha256(c["email"].encode()).hexdigest()[:24],
            "email": c["email"],
            "email_verified": True,
            "name": c["name"],
            "nonce": c["nonce"],
            "iat": now,
            "exp": now + 300,
        }
        return {"id_token": jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self._kid})}


def register_dev_idp(app: FastAPI, services) -> None:
    def idp_of(svc) -> DevIdP:
        if svc.dev_idp is None:
            raise HTTPException(404, "Not Found")
        return svc.dev_idp

    @app.get("/dev-idp/authorize", include_in_schema=False)
    async def dev_authorize(request: Request, svc=Depends(services)) -> HTMLResponse:
        idp_of(svc)
        q = request.query_params
        fields = {k: q.get(k, "") for k in ("state", "nonce", "redirect_uri", "code_challenge", "login_hint")}
        hidden = "".join(
            f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in fields.items() if k != "login_hint"
        )
        email = html.escape(fields["login_hint"])
        page = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Test sign-in</title><style>body{{font:15px system-ui;max-width:420px;margin:12vh auto;padding:0 16px}}
label{{display:block;margin:12px 0 4px}}input{{font:inherit;width:100%;padding:8px;box-sizing:border-box}}
button{{margin-top:16px;font:inherit;padding:8px 16px}}p{{color:#666}}</style></head><body>
<h1>Test sign-in</h1>
<p>A pretend SSO provider for trying the assistant locally. It signs you in as whoever you type.</p>
<form method="post" action="/dev-idp/authorize">{hidden}
<label for="email">Email</label>
<input id="email" name="email" type="email" required value="{email}">
<label for="name">Name</label><input id="name" name="name" required>
<button type="submit">Sign in</button></form></body></html>"""
        return HTMLResponse(page)

    @app.post("/dev-idp/authorize", include_in_schema=False)
    async def dev_authorize_post(request: Request, svc=Depends(services)) -> RedirectResponse:
        idp = idp_of(svc)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        redirect_uri = form.get("redirect_uri", "")
        if not redirect_uri.endswith("/auth/sso/callback") or not form.get("email"):
            raise HTTPException(400, "bad test sign-in request")
        code = idp.issue_code(
            form["email"].strip().lower(),
            form.get("name", "").strip() or form["email"],
            form.get("nonce", ""),
            form.get("code_challenge", ""),
            redirect_uri,
        )
        return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': form.get('state', '')})}", 303)
