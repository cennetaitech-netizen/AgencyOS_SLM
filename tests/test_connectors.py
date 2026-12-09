"""Ad platform connections: sign-in, accounts, syncs with re-pulls, errors, roles, and the Google Ads and Meta APIs."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import func, update

from chat_service.api.app import create_app
from chat_service.config import Settings, production_problems
from chat_service.connectors.base import Account, AuthExpired, ConnectorError
from chat_service.connectors.google_ads import GoogleAds
from chat_service.connectors.meta import Meta
from chat_service.connectors.sample import Sample
from chat_service.db.schema import data_connections


def who(org, roles="planner", clients=None):
    h = {"X-Dev-User-Id": str(uuid.uuid4()), "X-Dev-Org-Id": str(org), "X-Dev-Roles": roles, "X-Dev-Name": "Priya"}
    if clients is not None:
        h["X-Dev-Clients"] = clients
    return h


@pytest.fixture
async def site(engine, settings):
    settings.auth_provider = "dev"
    settings.product_adapter = "store"
    settings.sample_connector = True
    app = create_app(settings, db=engine)
    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()
    svc = app.state.services
    svc.connectors.kick = lambda *a, **k: None  # tests run each sync themselves, with a fixed "today"
    yield httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"), svc
    await ctx.__aexit__(None, None, None)


async def connect_sample(c, h) -> str:
    r = await c.post("/chat/connectors/sample/start", headers=h)
    assert r.status_code == 200, r.text
    url = urlparse(r.json()["authorize_url"])
    assert url.path == "/chat/connectors/sample/authorize"
    r = await c.get(f"{url.path}?{url.query}")  # the pretend platform sends the browser straight back
    assert r.status_code == 303
    back = urlparse(r.headers["location"])
    r = await c.get(f"{back.path}?{back.query}")
    assert r.status_code == 303, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["connection"][0]


async def test_connect_choose_accounts_and_sync_the_sample_platform(site):
    c, svc = site
    org = uuid.uuid4()
    h = who(org)
    listed = (await c.get("/chat/connectors", headers=h)).json()
    assert {p["platform"]: p["configured"] for p in listed["platforms"]} == {
        "google_ads": False,
        "meta": False,
        "sample": True,
    }
    assert (await c.post("/chat/connectors/google_ads/start", headers=h)).status_code == 422  # needs app keys

    cid = await connect_sample(c, h)
    conn = (await c.get(f"/chat/connectors/{cid}", headers=h)).json()
    assert (conn["status"], conn["name"], conn["settings"]["levels"]) == (
        "setup",
        "Sample account",
        ["campaign", "keyword", "device"],
    )
    assert "credentials" not in conn
    accounts = (await c.get(f"/chat/connectors/{cid}/accounts", headers=h)).json()["accounts"]
    assert [a["id"] for a in accounts] == ["sample-101", "sample-202"]

    bad = await c.patch(f"/chat/connectors/{cid}", json={"accounts": [{"id": "nope", "client_name": "X"}]}, headers=h)
    assert bad.status_code == 422
    r = await c.patch(
        f"/chat/connectors/{cid}",
        json={"accounts": [{"id": "sample-101", "client_name": "Sample Brand"}], "history_days": 10},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["sync_requested"]) == ("active", True)

    first = await svc.connectors.sync(uuid.UUID(cid), "manual", today=date(2026, 11, 10))
    assert first["status"] == "ok", first
    acct = first["summary"]["sample-101"]
    assert (acct["from"], acct["to"]) == ("2026-11-01", "2026-11-10")
    assert acct["campaign"]["campaign_days"] == 30  # 3 campaigns × 10 days
    summary = (await c.get("/chat/data/summary", headers=h)).json()
    assert (summary["clients"], summary["campaigns"], summary["daily_rows"]) == (1, 3, 30)

    # Keyword and device rows add up to the campaign figures (the platform's campaign report wins anyway).
    rng = {"preset": "custom", "date_from": "2026-11-01", "date_to": "2026-11-10"}
    total = (await c.post("/chat/data/query", json={"chart": {"kind": "number"}, "range": rng}, headers=h)).json()
    by_kw = (
        await c.post("/chat/data/query", json={"chart": {"kind": "bar", "group": "keyword"}, "range": rng}, headers=h)
    ).json()
    by_dev = (
        await c.post("/chat/data/query", json={"chart": {"kind": "bar", "group": "device"}, "range": rng}, headers=h)
    ).json()
    assert round(sum(b["value"] for b in by_kw["bars"]), 2) == pytest.approx(total["value"])
    assert {b["name"] for b in by_dev["bars"]} == {"Mobile", "Desktop", "Tablet"}
    fields = {f["key"] for f in (await c.get("/chat/data/fields", headers=h)).json()["fields"]}
    assert {"search_impr_share", "keyword", "device"} <= fields

    # The next sync starts a few days before the last day pulled, because platforms revise recent days.
    second = await svc.connectors.sync(uuid.UUID(cid), "scheduled", today=date(2026, 11, 12))
    assert (second["summary"]["sample-101"]["from"], second["summary"]["sample-101"]["to"]) == (
        "2026-11-07",
        "2026-11-12",
    )
    assert (await c.get("/chat/data/summary", headers=h)).json()["daily_rows"] == 36
    runs = (await c.get(f"/chat/connectors/{cid}/runs", headers=h)).json()["runs"]
    assert [(x["kind"], x["status"]) for x in runs] == [("scheduled", "ok"), ("first", "ok")]
    conn = (await c.get(f"/chat/connectors/{cid}", headers=h)).json()
    assert (conn["status"], conn["synced_through"], conn["last_error"]) == ("active", "2026-11-12", None)

    # Disconnecting forgets the sign-in; the figures stay.
    assert (await c.delete(f"/chat/connectors/{cid}", headers=h)).status_code == 204
    assert (await c.get("/chat/connectors", headers=h)).json()["connections"] == []
    assert (await c.get("/chat/data/summary", headers=h)).json()["daily_rows"] == 36


async def test_who_can_manage_connections(site):
    c, _ = site
    org = uuid.uuid4()
    h = who(org)
    cid = await connect_sample(c, h)
    member, limited, outsider = who(org, "member"), who(org, "planner", "cl_x"), who(uuid.uuid4(), "org_admin")
    listed = (await c.get("/chat/connectors", headers=member)).json()
    assert (listed["can_manage"], listed["connections"]) == (False, [])
    assert (await c.post("/chat/connectors/sample/start", headers=member)).status_code == 403
    assert (await c.post("/chat/connectors/sample/start", headers=limited)).status_code == 403
    assert (await c.get(f"/chat/connectors/{cid}", headers=limited)).status_code == 403
    assert (await c.get(f"/chat/connectors/{cid}", headers=outsider)).status_code == 404
    assert (await c.delete(f"/chat/connectors/{cid}", headers=outsider)).status_code == 404


async def test_sign_in_state_is_one_time_and_redirects_are_checked(site):
    c, _ = site
    r = await c.get("/chat/connectors/callback?state=made-up&code=x")
    assert r.status_code == 303 and "connection_error" in r.headers["location"]
    r = await c.get("/chat/connectors/sample/authorize?state=s&redirect_uri=https://evil.example/cb")
    assert r.status_code == 400
    h = who(uuid.uuid4())
    url = urlparse((await c.post("/chat/connectors/sample/start", headers=h)).json()["authorize_url"])
    state = parse_qs(url.query)["state"][0]
    assert "connection=" in (await c.get(f"/chat/connectors/callback?state={state}&code=sample")).headers["location"]
    again = await c.get(f"/chat/connectors/callback?state={state}&code=sample")  # the state can't be used twice
    assert "connection_error" in again.headers["location"]


async def test_failed_syncs_are_recorded_and_retried(site):
    c, svc = site
    org = uuid.uuid4()
    h = who(org)
    cid = await connect_sample(c, h)
    await c.patch(
        f"/chat/connectors/{cid}", json={"accounts": [{"id": "sample-202", "client_name": "Retail"}]}, headers=h
    )

    class Broken(Sample):
        def __init__(self, exc):
            super().__init__()
            self.exc = exc

        async def fetch(self, *a, **k):
            raise self.exc

    svc.connectors.connectors["sample"] = Broken(ConnectorError("Sample API error (500): try later"))
    out = await svc.connectors.sync(uuid.UUID(cid), today=date(2026, 11, 10))
    assert out["status"] == "error"
    conn = (await c.get(f"/chat/connectors/{cid}", headers=h)).json()
    assert (conn["status"], conn["last_error"], conn["synced_through"]) == (
        "error",
        "Sample API error (500): try later",
        None,
    )
    assert await svc.connectors.run_due() == 0  # not due again until its next scheduled time
    async with svc.db.begin() as conn:  # 7 hours later
        await conn.execute(update(data_connections).values(last_sync_at=func.now() - timedelta(hours=7)))
    assert await svc.connectors.run_due() == 1  # an errored connection is tried again by the scheduled job

    svc.connectors.connectors["sample"] = Broken(
        AuthExpired("Sample no longer accepts this connection: connect it again.")
    )
    await svc.connectors.sync(uuid.UUID(cid), today=date(2026, 11, 10))
    conn = (await c.get(f"/chat/connectors/{cid}", headers=h)).json()
    assert conn["status"] == "reconnect" and "connect it again" in conn["last_error"]
    assert (await c.post(f"/chat/connectors/{cid}/sync", headers=h)).status_code == 422
    assert await svc.connectors.run_due() == 0  # never retried until someone connects again

    svc.connectors.connectors["sample"] = Sample()
    assert production_problems(Settings(env="production", sample_connector=True))  # never in production
    assert any("SAMPLE_CONNECTOR" in p for p in production_problems(Settings(env="production", sample_connector=True)))


# --------------------------------------------------------------------------- the platform APIs, with recorded-style replies


def transport(handler):
    calls = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(wrapped)), calls


async def test_google_ads_accounts_and_keyword_rows():
    seen_429 = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            body = dict(x.split("=") for x in req.content.decode().split("&"))
            if body["refresh_token"] == "dead":
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        assert req.headers["Authorization"] == "Bearer at"
        if req.url.path.endswith("customers:listAccessibleCustomers"):
            return httpx.Response(200, json={"resourceNames": ["customers/111", "customers/999"]})
        if req.url.path.endswith("googleAds:search"):
            cid = req.url.path.split("/")[3]
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "customer": {
                                "id": cid,
                                "descriptiveName": "Acme" if cid == "111" else "Manager",
                                "currencyCode": "INR",
                                "timeZone": "Asia/Kolkata",
                                "manager": cid == "999",
                            }
                        }
                    ]
                },
            )
        if req.url.path.endswith("googleAds:searchStream"):
            if seen_429["n"] == 0:  # the first try is told to slow down
                seen_429["n"] += 1
                return httpx.Response(429, headers={"Retry-After": "0"})
            q = json.loads(req.content)["query"]
            assert "FROM keyword_view" in q and "segments.date BETWEEN '2026-11-01' AND '2026-11-02'" in q
            return httpx.Response(
                200,
                json=[
                    {
                        "results": [
                            {
                                "segments": {"date": "2026-11-01"},
                                "campaign": {"id": "42", "name": "Brand"},
                                "adGroup": {"name": "Core"},
                                "adGroupCriterion": {"keyword": {"text": "acme shoes", "matchType": "EXACT"}},
                                "metrics": {
                                    "costMicros": "12345678",
                                    "impressions": "1000",
                                    "clicks": "50",
                                    "conversions": 4.0,
                                    "conversionsValue": 900.5,
                                    "historicalQualityScore": "8",
                                },
                            }
                        ]
                    }
                ],
            )
        return httpx.Response(404)

    http, calls = transport(handler)
    g = GoogleAds("cid", "secret", "123-456-7890", http=http, backoff_seconds=0)
    assert g.configured and "code_challenge=" in g.authorize_url("st", "http://t/cb", "ch")
    accounts = await g.accounts({"refresh_token": "rt"})
    assert [(a.id, a.name, a.timezone) for a in accounts] == [("111", "Acme", "Asia/Kolkata")]  # managers left out
    rows = await g.fetch({"refresh_token": "rt"}, accounts[0], "keyword", date(2026, 11, 1), date(2026, 11, 2), {})
    assert rows == [
        {
            "Day": "2026-11-01",
            "Campaign ID": "gads-111-42",
            "Campaign": "Brand",
            "Platform": "Google Ads",
            "Cost": 12.35,
            "Impressions": 1000,
            "Clicks": 50,
            "Conversions": 4.0,
            "Conversion value": 900.5,
            "Ad group": "Core",
            "Keyword": "acme shoes",
            "Match type": "EXACT",
            "Quality score": "8",
        }
    ]
    assert seen_429["n"] == 1 and any(c.headers.get("login-customer-id") == "1234567890" for c in calls)
    table = g.table(rows, "keyword")
    assert table.header[:9] == [
        "Day",
        "Client",
        "Campaign ID",
        "Campaign",
        "Platform",
        "Ad group",
        "Keyword",
        "Match type",
        "Cost",
    ]
    with pytest.raises(AuthExpired):
        await g.accounts({"refresh_token": "dead"})
    campaign_q = g.query("campaign", date(2026, 11, 1), date(2026, 11, 1))
    assert "metrics.search_impression_share" in campaign_q and "metrics.impressions > 0" not in campaign_q


async def test_meta_sign_in_accounts_and_breakdown_rows():
    def handler(req: httpx.Request) -> httpx.Response:
        p, q = req.url.path, dict(req.url.params)
        if p.endswith("/oauth/access_token"):
            if q.get("grant_type") == "fb_exchange_token":
                assert q["fb_exchange_token"] == "short"
                return httpx.Response(200, json={"access_token": "long", "expires_in": 5184000})
            return httpx.Response(200, json={"access_token": "short"})
        if p.endswith("/me"):
            return httpx.Response(200, json={"name": "Priya"})
        if q.get("access_token") == "expired":
            return httpx.Response(400, json={"error": {"code": 190, "message": "Session has expired"}})
        if p.endswith("/me/adaccounts"):
            if "after" in q:
                return httpx.Response(200, json={"data": [{"account_id": "2", "name": "Nova", "currency": "INR"}]})
            return httpx.Response(
                200,
                json={
                    "data": [{"account_id": "1", "name": "Acme", "currency": "INR", "timezone_name": "Asia/Kolkata"}],
                    "paging": {"next": "https://graph.facebook.com/v27.0/me/adaccounts?after=abc&access_token=long"},
                },
            )
        if p.endswith("/act_1/insights"):
            assert q["breakdowns"] == "age,gender" and q["time_increment"] == "1"
            assert json.loads(q["time_range"]) == {"since": "2026-11-01", "until": "2026-11-01"}
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "date_start": "2026-11-01",
                            "campaign_id": "77",
                            "campaign_name": "Leads",
                            "age": "25-34",
                            "gender": "female",
                            "spend": "120.50",
                            "impressions": "4000",
                            "clicks": "90",
                            "inline_link_clicks": "60",
                            "reach": "3000",
                            "frequency": "1.33",
                            "actions": [
                                {"action_type": "omni_purchase", "value": "3"},
                                {"action_type": "purchase", "value": "3"},
                                {"action_type": "lead", "value": "7"},
                            ],
                            "action_values": [{"action_type": "omni_purchase", "value": "450"}],
                            "video_p25_watched_actions": [{"action_type": "video_view", "value": "100"}],
                        }
                    ]
                },
            )
        return httpx.Response(404)

    http, _ = transport(handler)
    m = Meta("app", "secret", http=http, backoff_seconds=0)
    creds, name = await m.exchange("code", "http://t/cb", None)
    assert (creds["access_token"], name) == ("long", "Priya")
    accounts = await m.accounts(creds)
    assert [a.id for a in accounts] == ["1", "2"]  # both pages
    rows = await m.fetch(creds, Account("1", "Acme"), "age_gender", date(2026, 11, 1), date(2026, 11, 1), {})
    (row,) = rows
    assert (row["Cost"], row["Clicks"], row["Clicks (all)"], row["Conversions"], row["Conversion value"]) == (
        120.5,
        60,
        90,
        3,
        450,
    )
    assert (row["Age"], row["Gender"], row["Leads"], row["Reach"], row["Video played to 25%"]) == (
        "25-34",
        "female",
        7,
        3000,
        100,
    )
    with pytest.raises(AuthExpired):
        await m.accounts({"access_token": "expired"})
    with pytest.raises(ConnectorError):
        await m.fetch(creds, Account("9", "None"), "campaign", date(2026, 11, 1), date(2026, 11, 1), {})
