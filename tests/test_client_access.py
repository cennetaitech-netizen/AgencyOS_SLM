"""A member limited to some of the agency's clients sees only those: data, charts, dashboards, breakdowns, the chat."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from chat_service.accounts.passwords import hash_password
from chat_service.api.app import create_app
from chat_service.llm.fake import FakeModelClient, FakeTurn

CSV = (
    "Date,Client,Campaign,Platform,Keyword,Spend,Impressions,Clicks,Conversions\n"
    "2026-11-01,Acme Foods,Acme Search,Google Ads,acme snacks,100,1000,50,5\n"
    "2026-11-01,Acme Foods,Acme Search,Google Ads,acme chips,40,500,20,2\n"
    "2026-11-01,Nova Fitness,Nova Leads,Google Ads,nova gym,300,3000,90,9\n"
    "2026-11-02,Nova Fitness,Nova Leads,Google Ads,secret promo,200,2000,60,6\n"
)


def who(org, roles="planner", clients=None):
    h = {"X-Dev-User-Id": str(uuid.uuid4()), "X-Dev-Org-Id": str(org), "X-Dev-Roles": roles, "X-Dev-Name": "Priya"}
    if clients is not None:
        h["X-Dev-Clients"] = clients
    return h


@pytest.fixture
async def make_app(engine, settings):
    settings.auth_provider = "dev"
    settings.product_adapter = "store"
    opened = []

    async def make(turns=()):
        model = FakeModelClient(list(turns))
        app = create_app(settings, db=engine, model=model)
        ctx = app.router.lifespan_context(app)
        await ctx.__aenter__()
        opened.append(ctx)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"), model

    yield make
    for ctx in opened:
        await ctx.__aexit__(None, None, None)


async def setup(c, org):
    h = who(org, "org_admin,planner")
    r = await c.post("/chat/data/imports?filename=x.csv", content=CSV.encode(), headers=h)
    assert r.status_code == 201, r.text
    imp = r.json()["import_id"]
    assert (await c.post(f"/chat/data/imports/{imp}/commit", json={}, headers=h)).status_code == 200
    clients = {x["name"]: x["client_id"] for x in (await c.get("/chat/data/clients", headers=h)).json()["clients"]}
    camps = {x["name"]: x["campaign_id"] for x in (await c.get("/chat/data/campaigns", headers=h)).json()["campaigns"]}
    return h, clients, camps, imp


async def query(c, h, chart, status=200, **extra):
    body = {"chart": chart, "range": {"preset": "custom", "date_from": "2026-11-01", "date_to": "2026-11-02"}, **extra}
    r = await c.post("/chat/data/query", json=body, headers=h)
    assert r.status_code == status, r.text
    return r.json()


async def test_a_limited_member_sees_only_their_clients(make_app):
    c, _ = await make_app()
    org = uuid.uuid4()
    admin, clients, camps, imp = await setup(c, org)
    acme, nova = clients["Acme Foods"], clients["Nova Fitness"]
    h = who(org, "planner", acme)

    summary = (await c.get("/chat/data/summary", headers=h)).json()
    assert (summary["clients"], summary["campaigns"], summary["total_spend"]) == (1, 1, 140)
    assert summary["can_edit"] is False and summary["can_delete"] is False  # read only
    assert summary["limited_to_some_clients"] is True
    nobody = (await c.get("/chat/data/summary", headers=who(org, "member", "cl_other"))).json()
    assert (nobody["clients"], nobody["daily_rows"], nobody["limited_to_some_clients"]) == (0, 0, True)
    assert [x["name"] for x in (await c.get("/chat/data/clients", headers=h)).json()["clients"]] == ["Acme Foods"]
    assert [x["name"] for x in (await c.get("/chat/data/campaigns", headers=h)).json()["campaigns"]] == ["Acme Search"]
    assert (await c.get(f"/chat/data/campaigns/{camps['Nova Leads']}/daily", headers=h)).status_code == 404
    assert (await c.get(f"/chat/data/campaigns/{camps['Acme Search']}/daily", headers=h)).status_code == 200
    # Import files can hold any client's figures: hidden.
    assert (await c.get("/chat/data/imports", headers=h)).json()["imports"] == []
    assert (await c.get(f"/chat/data/imports/{imp}", headers=h)).status_code == 404
    # No changes: imports and edits could touch other clients.
    assert (await c.post("/chat/data/clients", json={"name": "X"}, headers=h)).status_code == 403
    assert (await c.post("/chat/data/imports?filename=x.csv", content=CSV.encode(), headers=h)).status_code == 403
    camp = camps["Acme Search"]
    assert (await c.patch(f"/chat/data/campaigns/{camp}", json={"name": "Y"}, headers=h)).status_code == 403

    # Charts: totals, groups and breakdown values leave other clients out; asking for them is "not found".
    assert (await query(c, h, {"kind": "number", "metric": "spend"}))["value"] == 140
    by_client = await query(c, h, {"kind": "bar", "group": "client"})
    assert [b["name"] for b in by_client["bars"]] == ["Acme Foods"]
    keywords = await query(c, h, {"kind": "bar", "group": "keyword"})
    assert [b["name"] for b in keywords["bars"]] == ["acme snacks", "acme chips"]
    await query(c, h, {"kind": "number", "client_id": nova}, status=404)
    await query(c, h, {"kind": "number", "campaign_id": camps["Nova Leads"]}, status=404)
    await query(c, h, {"kind": "number"}, status=404, client_id=nova)  # a dashboard filtered to another client
    fields = (await c.get("/chat/data/fields", headers=h)).json()
    assert fields["can_edit"] is False
    assert next(b for b in fields["breakdowns"] if b["key"] == "keyword")["top_values"] == ["acme snacks", "acme chips"]

    # Dashboards are shared by the agency: viewable, not changeable.
    did = (await c.post("/chat/dashboards", json={"name": "All", "starter": True}, headers=admin)).json()[
        "dashboard_id"
    ]
    listed = (await c.get("/chat/dashboards", headers=h)).json()
    assert listed["can_edit"] is False and listed["dashboards"][0]["dashboard_id"] == did
    assert (await c.post("/chat/dashboards", json={"name": "Mine"}, headers=h)).status_code == 403
    assert (await c.post(f"/chat/dashboards/{did}/tiles", json={"kind": "number"}, headers=h)).status_code == 403

    # Without a limit, the same planner sees both clients.
    everyone = who(org, "planner")
    assert (await query(c, everyone, {"kind": "number", "metric": "spend"}))["value"] == 640
    assert (await c.get("/chat/me", headers=h)).json()["client_ids"] == [acme]
    assert (await c.get("/chat/me", headers=everyone)).json()["client_ids"] is None


async def test_the_chat_answers_only_from_the_members_clients(make_app):
    dates = {"date_from": "2026-11-01", "date_to": "2026-11-02"}
    turns = [
        FakeTurn(
            tool_calls=[
                ("list_clients", {}),
                ("list_campaigns", {}),
                ("get_campaign_performance", {"client_id": "NOVA", **dates}),
                ("get_campaign_details", {"campaign_id": "NOVA_CAMP"}),
                ("find_fields", {"query": ""}),
                ("get_metrics", {"fields": ["spend"], "breakdown": "client", **dates}),
                ("show_chart", {"kind": "bar", "metric": "spend", "group": "keyword", **dates}),
                ("show_chart", {"kind": "number", "metric": "spend", "client_id": "NOVA", **dates}),
            ]
        ),
        FakeTurn("Acme spent 140."),
    ]
    c, model = await make_app(turns)
    org = uuid.uuid4()
    _, clients, camps, _ = await setup(c, org)
    staff = who(uuid.uuid4(), "agencyos_staff")
    await c.put(f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True}, headers=staff)
    args = model.turns[0].tool_calls
    args[2][1]["client_id"] = clients["Nova Fitness"]
    args[3][1]["campaign_id"] = camps["Nova Leads"]
    args[7][1]["client_id"] = clients["Nova Fitness"]
    h = who(org, "member", clients["Acme Foods"])
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]
    r = await c.post(f"/chat/conversations/{conv}/messages", json={"text": "how are my clients?"}, headers=h)
    assert r.status_code == 200
    out = [json.loads(m["content"]) for m in model.requests[-1]["messages"] if m.get("role") == "tool"]
    listed, campaigns, perf, details, found, metrics, chart, other = out
    assert [x["name"] for x in listed["rows"]] == ["Acme Foods"]
    assert [x["name"] for x in campaigns["rows"]] == ["Acme Search"]
    assert "not found" in perf["error"] or "no client" in perf["error"]
    assert "not found" in details["error"]
    assert next(b for b in found["breakdowns"] if b["key"] == "keyword")["top_values"] == ["acme snacks", "acme chips"]
    assert metrics["rows"] == [{"client": "Acme Foods", "spend": 140}] and metrics["totals"]["spend"] == 140
    assert [b["name"] for b in chart["bars"]] == ["acme snacks", "acme chips"]
    assert "not found" in other["error"]
    assert "Nova" not in json.dumps(out) and "secret promo" not in json.dumps(out)


# --------------------------------------------------------------------------- set by an admin on the Team page

H = {"X-AOS-Request": "1"}
STRONG = "violet-harbour-71-lamp"


@pytest.fixture
async def site(engine, settings):
    settings.auth_provider = "accounts"
    settings.public_base_url = "http://t"
    app = create_app(settings, db=engine)
    ctx = app.router.lifespan_context(app)
    await ctx.__aenter__()
    svc = app.state.services

    def browser() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

    yield svc, browser
    await ctx.__aexit__(None, None, None)


async def signed_in(browser, email, password, new=STRONG):
    c = browser()
    r = await c.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    if r.json().get("must_change_password"):
        assert (await c.post("/auth/password", json={"new": new}, headers=H)).status_code == 200
    return c


async def test_admins_limit_a_member_to_some_clients(site):
    svc, browser = site
    await svc.accounts.create_user(
        "staff@agencyos.test", "Staff", hash_password(STRONG), password_allowed=True, is_staff=True
    )
    staff = await signed_in(browser, "staff@agencyos.test", STRONG)
    r = await staff.post(
        "/chat/admin/agencies",
        json={"name": "Acme Media", "admin_email": "admin@acme.test", "admin_name": "Ana"},
        headers=H,
    )
    agency = r.json()
    admin = await signed_in(browser, "admin@acme.test", agency["temporary_password"])
    ah = {**H, "X-Org-Id": agency["org_id"]}
    r = await admin.post("/chat/data/imports?filename=x.csv", content=CSV.encode(), headers=ah)
    assert r.status_code == 201, r.text
    assert (
        await admin.post(f"/chat/data/imports/{r.json()['import_id']}/commit", json={}, headers=ah)
    ).status_code == 200
    clients = {x["name"]: x["client_id"] for x in (await admin.get("/chat/data/clients", headers=ah)).json()["clients"]}
    r = await admin.post(
        "/chat/team/members",
        json={"email": "kai@acme.test", "name": "Kai", "role": "planner", "generate_password": True},
        headers=ah,
    )
    kai_id = r.json()["user_id"]
    kai = await signed_in(browser, "kai@acme.test", r.json()["temporary_password"])
    assert (await kai.get("/chat/data/summary")).json()["clients"] == 2

    url = f"/chat/team/members/{kai_id}/clients"
    r = await admin.put(url, json={"client_ids": [clients["Acme Foods"]]}, headers=ah)
    assert r.status_code == 200, r.text
    me = (await kai.get("/chat/me")).json()  # takes effect at once, without signing in again
    assert me["client_ids"] == [clients["Acme Foods"]]
    summary = (await kai.get("/chat/data/summary")).json()
    assert (summary["clients"], summary["can_edit"]) == (1, False)
    members = {m["user_id"]: m for m in (await admin.get("/chat/team/members", headers=ah)).json()["members"]}
    assert members[kai_id]["client_ids"] == [clients["Acme Foods"]]

    assert (await admin.put(url, json={"client_ids": ["cl_nobody"]}, headers=ah)).status_code == 422
    assert (await admin.put(url, json={"client_ids": []}, headers=ah)).status_code == 422
    admin_id = (await admin.get("/auth/me")).json()["user"]["user_id"]
    r = await admin.put(
        f"/chat/team/members/{admin_id}/clients", json={"client_ids": [clients["Acme Foods"]]}, headers=ah
    )
    assert r.status_code == 422 and "Admins see every client" in r.json()["detail"]
    assert (await kai.put(url, json={"client_ids": None}, headers=H)).status_code == 403  # only admins

    assert (await admin.put(url, json={"client_ids": None}, headers=ah)).status_code == 200
    assert (await kai.get("/chat/data/summary")).json()["clients"] == 2


async def test_the_chat_says_why_a_limited_member_sees_no_clients(engine):
    from chat_service.data.store import DataStore, StoreProductAPI
    from chat_service.tools.registry import ToolContext

    api = StoreProductAPI(DataStore(engine))
    ctx = ToolContext(org_id=uuid.uuid4(), user_id=uuid.uuid4(), request_id="r", client_ids=("cl_other",))
    listed = await api.call(ctx, "list_clients", {})
    assert listed["rows"] == [] and "only some of the agency's clients" in listed["note"]
    everyone = await api.call(ToolContext(org_id=ctx.org_id, user_id=ctx.user_id, request_id="r"), "list_clients", {})
    assert "No campaign data has been added" in everyone["note"]
