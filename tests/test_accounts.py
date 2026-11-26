"""User accounts: password and SSO sign-in, access requests and approval, admins managing people, SSO settings."""

from __future__ import annotations

import time
import uuid
from urllib.parse import parse_qs, unquote_plus, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from chat_service.accounts.oidc import OIDCClient
from chat_service.accounts.passwords import hash_password, password_problem, verify_password
from chat_service.api.app import create_app

H = {"X-AOS-Request": "1"}
STRONG = "violet-harbour-71-lamp"


@pytest.fixture
async def site(engine, settings):
    settings.auth_provider = "accounts"
    settings.dev_idp = True
    settings.public_base_url = "http://t"
    settings.login_lock_after = 3
    app = create_app(settings, db=engine)
    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()
    svc = app.state.services

    def browser() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    yield svc, browser
    await ctx.__aexit__(None, None, None)


async def login(c: httpx.AsyncClient, email: str, password: str, status: int = 200) -> dict:
    r = await c.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == status, r.text
    return r.json()


async def make_staff(svc, browser, email="staff@agencyos.test"):
    await svc.accounts.create_user(email, "Staff", hash_password(STRONG), password_allowed=True, is_staff=True)
    c = browser()
    await login(c, email, STRONG)
    return c


async def make_agency(staff_c, name="Acme Media", admin="admin@acme.test"):
    r = await staff_c.post(
        "/chat/admin/agencies", json={"name": name, "admin_email": admin, "admin_name": "Ana"}, headers=H
    )
    assert r.status_code == 201, r.text
    return r.json()


async def first_sign_in(browser, email: str, temp: str) -> httpx.AsyncClient:
    c = browser()
    assert (await login(c, email, temp))["must_change_password"] is True
    r = await c.post("/auth/password", json={"new": STRONG}, headers=H)
    assert r.status_code == 200, r.text
    return c


async def dev_sso(browser, email: str, name: str = "Ravi") -> tuple[httpx.AsyncClient, httpx.Response]:
    """Sign in through the pretend SSO provider, following the redirects like a browser."""
    c = browser()
    r = await c.get("/auth/sso/start", params={"connection": "dev"})
    assert r.status_code == 303
    q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
    form = {
        "email": email,
        "name": name,
        "state": q["state"],
        "nonce": q["nonce"],
        "redirect_uri": q["redirect_uri"],
        "code_challenge": q["code_challenge"],
    }
    r = await c.post("/dev-idp/authorize", data=form)
    assert r.status_code == 303
    cb = urlparse(r.headers["location"])
    r = await c.get(f"{cb.path}?{cb.query}")
    return c, r


def test_password_rules_and_hashing():
    h = hash_password(STRONG)
    assert h.startswith("scrypt$") and STRONG not in h
    assert verify_password(STRONG, h) and not verify_password("wrong", h) and not verify_password(STRONG, None)
    assert password_problem("short") == "Use at least 12 characters."
    assert password_problem("aaaaaaaaaaaaaa") is not None
    assert password_problem("priya.sharma-2026!", "priya.sharma@acme.test") is not None
    assert password_problem(STRONG, "priya@acme.test") is None


async def test_admin_created_agency_first_password_and_roles(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    agency = await make_agency(staff)
    assert agency["admin"]["email"] == "admin@acme.test" and len(agency["temporary_password"]) >= 12

    c = browser()
    assert (await login(c, "admin@acme.test", agency["temporary_password"]))["must_change_password"] is True
    r = await c.get("/chat/me")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "password_change_required"
    r = await c.post("/auth/password", json={"new": "password1234"}, headers=H)
    assert r.status_code == 422
    assert (await c.post("/auth/password", json={"new": STRONG}, headers=H)).status_code == 200
    me = (await c.get("/chat/me")).json()  # one agency: chosen automatically
    assert me["org_id"] == agency["org_id"] and set(me["roles"]) == {"planner", "org_admin"}

    # The session cookie can't be used to change things without the custom header (another site's form can't).
    assert (await c.post("/chat/conversations", json={})).status_code == 403
    assert (await c.post("/chat/conversations", json={}, headers=H)).status_code in (200, 201)

    # Signing out ends the session on the server.
    assert (await c.post("/auth/logout", headers=H)).status_code == 200
    assert (await c.get("/auth/me")).status_code == 401


async def test_wrong_passwords_lock_the_account(site):
    svc, browser = site
    await svc.accounts.create_user("p@acme.test", "P", hash_password(STRONG), password_allowed=True)
    c = browser()
    for _ in range(3):
        r = await login(c, "p@acme.test", "not-the-password", status=401)
        assert r["detail"]["message"] == "The email or password is wrong."
    await login(c, "p@acme.test", STRONG, status=423)  # locked even with the right password
    await login(c, "nobody@acme.test", STRONG, status=401)  # same answer as a wrong password


async def test_sso_sign_in_then_request_access_and_approval(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    agency = await make_agency(staff)
    admin = await first_sign_in(browser, "admin@acme.test", agency["temporary_password"])
    admin_h = {**H, "X-Org-Id": agency["org_id"]}

    ravi, r = await dev_sso(browser, "ravi@freelance.test")
    assert r.status_code == 303 and r.headers["location"] == "/"
    me = (await ravi.get("/auth/me")).json()
    assert me["user"]["email"] == "ravi@freelance.test" and me["sso"] is True and me["memberships"] == []
    r = await ravi.get("/chat/me")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "no_access"  # nothing until approved

    r = await ravi.post("/auth/requests", json={"join_code": "WRONG123"}, headers=H)
    assert r.status_code == 404
    code = agency["join_code"].lower()[:4] + "-" + agency["join_code"].lower()[4:]  # typed loosely
    r = await ravi.post("/auth/requests", json={"join_code": code, "note": "Buyer on the Zest account"}, headers=H)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert (await ravi.get("/chat/me")).status_code == 403

    people = (await admin.get("/chat/team/members", headers=admin_h)).json()["members"]
    pending = [m for m in people if m["status"] == "pending"]
    assert [(m["email"], m["request_note"], m["sign_in"]) for m in pending] == [
        ("ravi@freelance.test", "Buyer on the Zest account", ["sso"])
    ]
    uid = pending[0]["user_id"]
    r = await admin.post(f"/chat/team/members/{uid}/approve", json={"role": "planner"}, headers=admin_h)
    assert r.status_code == 200, r.text
    assert (
        await admin.post(f"/chat/team/members/{uid}/approve", json={"role": "planner"}, headers=admin_h)
    ).status_code == 422
    me = (await ravi.get("/chat/me")).json()
    assert me["roles"] == ["planner"] and me["org_id"] == agency["org_id"]

    # Signing in again with the same SSO account finds the same person.
    again, _ = await dev_sso(browser, "ravi@freelance.test")
    assert (await again.get("/auth/me")).json()["user"]["user_id"] == uid

    # Members can't manage people.
    assert (await ravi.get("/chat/team/members", headers={"X-Org-Id": agency["org_id"]})).status_code == 403


async def test_declined_requests_and_several_agencies(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    acme = await make_agency(staff, "Acme Media", "admin@acme.test")
    nova = await make_agency(staff, "Nova Digital", "admin@nova.test")
    acme_admin = await first_sign_in(browser, "admin@acme.test", acme["temporary_password"])
    nova_admin = await first_sign_in(browser, "admin@nova.test", nova["temporary_password"])
    ah, nh = {**H, "X-Org-Id": acme["org_id"]}, {**H, "X-Org-Id": nova["org_id"]}

    sam, _ = await dev_sso(browser, "sam@group.test", "Sam")
    sam_id = (await sam.get("/auth/me")).json()["user"]["user_id"]
    await sam.post("/auth/requests", json={"join_code": acme["join_code"]}, headers=H)
    await sam.post("/auth/requests", json={"join_code": nova["join_code"]}, headers=H)
    assert (await acme_admin.post(f"/chat/team/members/{sam_id}/reject", headers=ah)).status_code == 200
    r = await sam.post("/auth/requests", json={"join_code": acme["join_code"]}, headers=H)
    assert r.status_code == 422 and "tomorrow" in r.json()["detail"]
    await nova_admin.post(f"/chat/team/members/{sam_id}/approve", json={"role": "member"}, headers=nh)

    # A declined request stays declined; approving it later needs a new request.
    r = await acme_admin.post(f"/chat/team/members/{sam_id}/approve", json={"role": "member"}, headers=ah)
    assert r.status_code == 422
    statuses = {m["name"]: m["status"] for m in (await sam.get("/auth/me")).json()["memberships"]}
    assert statuses == {"Acme Media": "rejected", "Nova Digital": "active"}

    # With access to two agencies, the app says which one; without access it's refused.
    await acme_admin.post("/chat/team/members", json={"email": "sam@group.test", "role": "planner"}, headers=ah)
    assert (await sam.get("/chat/me")).status_code == 409
    assert (await sam.get("/chat/me", headers={"X-Org-Id": acme["org_id"]})).json()["roles"] == ["planner"]
    assert (await sam.get("/chat/me", headers={"X-Org-Id": str(uuid.uuid4())})).status_code == 403

    # Removing someone takes effect on their next request.
    assert (await acme_admin.delete(f"/chat/team/members/{sam_id}", headers=ah)).status_code == 200
    assert (await sam.get("/chat/me", headers={"X-Org-Id": acme["org_id"]})).status_code == 403

    # Sam works with Nova too, so Acme's admin can't reset Sam's password (staff can).
    await acme_admin.post("/chat/team/members", json={"email": "sam@group.test", "role": "member"}, headers=ah)
    r = await acme_admin.post(f"/chat/team/members/{sam_id}/password", json={"generate_password": True}, headers=ah)
    assert r.status_code == 422 and "another agency" in r.json()["detail"]
    r = await staff.post(f"/chat/team/members/{sam_id}/password", json={"generate_password": True}, headers=ah)
    assert r.status_code == 200 and r.json()["temporary_password"]


async def test_admins_add_people_with_a_first_password(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    acme = await make_agency(staff)
    admin = await first_sign_in(browser, "admin@acme.test", acme["temporary_password"])
    ah = {**H, "X-Org-Id": acme["org_id"]}

    r = await admin.post(
        "/chat/team/members",
        json={"email": "Neha@Acme.test", "name": "Neha", "role": "planner", "generate_password": True},
        headers=ah,
    )
    assert r.status_code == 201, r.text
    neha = await first_sign_in(browser, "neha@acme.test", r.json()["temporary_password"])
    assert (await neha.get("/chat/me")).json()["roles"] == ["planner"]

    r = await admin.post(
        "/chat/team/members", json={"email": "kai@acme.test", "role": "member", "password": "short"}, headers=ah
    )
    assert r.status_code == 422
    r = await admin.post("/chat/team/members", json={"email": "neha@acme.test", "generate_password": True}, headers=ah)
    assert r.status_code == 422 and "already has an account" in r.json()["detail"]

    # Resetting signs them out everywhere and makes them choose a new one.
    neha_id = (await neha.get("/auth/me")).json()["user"]["user_id"]
    r = await admin.post(f"/chat/team/members/{neha_id}/password", json={"generate_password": True}, headers=ah)
    assert r.status_code == 200
    assert (await neha.get("/auth/me")).status_code == 401
    await first_sign_in(browser, "neha@acme.test", r.json()["temporary_password"])

    # An agency always keeps an admin.
    admin_id = (await admin.get("/auth/me")).json()["user"]["user_id"]
    r = await admin.patch(f"/chat/team/members/{admin_id}", json={"role": "member"}, headers=ah)
    assert r.status_code == 422 and "at least one admin" in r.json()["detail"]
    await admin.patch(f"/chat/team/members/{neha_id}", json={"role": "org_admin"}, headers=ah)
    assert (await admin.patch(f"/chat/team/members/{admin_id}", json={"role": "member"}, headers=ah)).status_code == 200


async def test_agency_sso_domains_and_required_sso(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    acme = await make_agency(staff)
    admin = await first_sign_in(browser, "admin@acme.test", acme["temporary_password"])
    ah = {**H, "X-Org-Id": acme["org_id"]}

    assert (await admin.post("/chat/team/account/domains", json={"domain": "gmail.com"}, headers=ah)).status_code == 422
    assert (await admin.post("/chat/team/account/domains", json={"domain": "acme.test"}, headers=ah)).status_code == 201
    sso = {
        "provider": "oidc",
        "issuer": "https://idp.acme.test",
        "client_id": "cid",
        "client_secret": "sec",
        "enforce": True,
    }
    r = await admin.put("/chat/team/account/sso", json=sso, headers=ah)
    assert r.status_code == 422 and "verified" in r.json()["detail"]  # a domain must be verified first
    assert (await admin.post("/chat/admin/domains/acme.test/verify", headers=ah)).status_code == 403
    assert (await staff.post("/chat/admin/domains/acme.test/verify", headers=H)).status_code == 200
    assert (
        await admin.put("/chat/team/account/sso", json={**sso, "issuer": "http://idp"}, headers=ah)
    ).status_code == 422
    r = await admin.put("/chat/team/account/sso", json=sso, headers=ah)
    assert r.status_code == 200 and r.json()["has_secret"] is True and "client_secret" not in r.json()
    assert (await admin.put("/chat/team/account/sso", json={**sso, "provider": "saml"}, headers=ah)).status_code == 422

    opts = (await browser().get("/auth/options", params={"email": "x@acme.test"})).json()
    assert opts["agency_sso"] == {"connection": f"org:{acme['org_id']}", "label": "Continue with Acme Media SSO"}
    assert opts["password"] is False
    assert (await browser().get("/auth/options", params={"email": "x@other.test"})).json()["agency_sso"] is None

    # People on the domain must use the agency's SSO...
    await svc.accounts.create_user("old@acme.test", "Old", hash_password(STRONG))
    r = await browser().post("/auth/login", json={"email": "old@acme.test", "password": STRONG})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "use_sso"
    _, r = await dev_sso(browser, "new@acme.test")
    assert "asks you to sign in with its own SSO" in parse_qs(urlparse(r.headers["location"]).query)["signin_error"][0]
    # ...except people an admin gave a password to.
    r = await admin.post(
        "/chat/team/members", json={"email": "contractor@acme.test", "generate_password": True}, headers=ah
    )
    await first_sign_in(browser, "contractor@acme.test", r.json()["temporary_password"])


async def test_agency_oidc_sign_in_checks_the_token(site):
    """A real OpenID Connect provider (Okta-style), played by a fake over HTTP: discovery, token, keys."""
    svc, browser = site
    staff = await make_staff(svc, browser)
    acme = await make_agency(staff)
    admin = await first_sign_in(browser, "admin@acme.test", acme["temporary_password"])
    ah = {**H, "X-Org-Id": acme["org_id"]}
    await admin.post("/chat/team/account/domains", json={"domain": "acme.test"}, headers=ah)
    await staff.post("/chat/admin/domains/acme.test/verify", headers=H)
    sso = {"provider": "oidc", "issuer": "https://idp.acme.test", "client_id": "acme-client", "client_secret": "s"}
    assert (await admin.put("/chat/team/account/sso", json=sso, headers=ah)).status_code == 200

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = {**jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "k1", "alg": "RS256"}
    token_claims: dict = {}

    def idp(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-configuration":
            base = "https://idp.acme.test"
            return httpx.Response(
                200,
                json={
                    "issuer": base,
                    "authorization_endpoint": f"{base}/authorize",
                    "token_endpoint": f"{base}/token",
                    "jwks_uri": f"{base}/keys",
                },
            )
        if request.url.path == "/keys":
            return httpx.Response(200, json={"keys": [jwk]})
        if request.url.path == "/token":
            form = parse_qs(request.content.decode())
            assert form["client_secret"] == ["s"] and form["code_verifier"][0]
            now = int(time.time())
            claims = {
                "iss": "https://idp.acme.test",
                "aud": "acme-client",
                "iat": now,
                "exp": now + 300,
                **token_claims,
            }
            return httpx.Response(
                200, json={"id_token": jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})}
            )
        return httpx.Response(404)

    svc.oidc = OIDCClient(httpx.AsyncClient(transport=httpx.MockTransport(idp)))

    async def sign_in(**claims) -> tuple[httpx.AsyncClient, str]:
        c = browser()
        r = await c.get("/auth/sso/start", params={"connection": f"org:{acme['org_id']}"})
        q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
        assert (
            r.headers["location"].startswith("https://idp.acme.test/authorize?")
            and q["code_challenge_method"] == "S256"
        )
        token_claims.clear()
        token_claims.update({"nonce": q["nonce"], **claims})
        r = await c.get("/auth/sso/callback", params={"code": "c1", "state": q["state"]})
        return c, unquote_plus(r.headers["location"])

    # The admin's existing password account is joined to their SSO identity (the agency vouches for acme.test).
    c, where = await sign_in(sub="okta|ana", email="admin@acme.test", email_verified=True)
    assert where == "/" and (await c.get("/chat/me", headers={"X-Org-Id": acme["org_id"]})).status_code == 200
    _, where = await sign_in(sub="okta|x", email="x@acme.test", nonce="replayed")
    assert "didn't match" in where
    _, where = await sign_in(sub="okta|x", email="x@acme.test", iss="https://evil.test")
    assert "isn't from the organisation" in where
    _, where = await sign_in(sub="okta|x", email="x@acme.test", aud="someone-else")
    assert "didn't pass our checks" in where
    r = await browser().get("/auth/sso/callback", params={"code": "c1", "state": "never-issued"})
    assert "expired" in unquote_plus(r.headers["location"])


async def test_staff_only(site):
    svc, browser = site
    staff = await make_staff(svc, browser)
    acme = await make_agency(staff)
    admin = await first_sign_in(browser, "admin@acme.test", acme["temporary_password"])
    assert (await admin.get("/chat/admin/agencies")).status_code == 403
    listed = (await staff.get("/chat/admin/agencies")).json()["agencies"]
    assert [(a["name"], a["members"]) for a in listed] == [("Acme Media", 1)]
    # Staff can work in any agency (support), with full rights there.
    me = (await staff.get("/chat/me", headers={"X-Org-Id": acme["org_id"]})).json()
    assert "agencyos_staff" in me["roles"]
