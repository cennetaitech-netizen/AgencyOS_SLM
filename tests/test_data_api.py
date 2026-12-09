"""Organisation data over HTTP: import a file, add data by hand, roles, isolation, and the chat reading it."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from chat_service.api.app import create_app
from chat_service.llm.fake import FakeModelClient, FakeTurn
from chat_service.tools.registry import ToolContext

CSV = (
    "Date,Campaign,Platform,Spend,Impressions,Clicks,Conversions,Revenue\n"
    "2026-11-01,Diwali Search,Google Ads,1000.50,10000,200,10,5000\n"
    "2026-11-02,Diwali Search,Google Ads,2000,20000,300,15,7000\n"
    "2026-11-01,Diwali Social,Meta,500,8000,100,4,1200\n"
    "2026-11-02,Diwali Social,Meta,oops,8000,100,4,1200\n"
)


def who(org, roles="planner", user=None, name="Priya"):
    return {
        "X-Dev-User-Id": str(user or uuid.uuid4()),
        "X-Dev-Org-Id": str(org),
        "X-Dev-Roles": roles,
        "X-Dev-Name": name,
    }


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
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t"), model, app

    yield make
    for ctx in opened:
        await ctx.__aexit__(None, None, None)


async def upload(c, h, text: str | bytes, filename="results.csv"):
    body = text.encode() if isinstance(text, str) else text
    return await c.post(f"/chat/data/imports?filename={filename}", content=body, headers=h)


async def test_import_preview_then_commit(make_app):
    c, _, _ = await make_app()
    org = uuid.uuid4()
    h = who(org)

    r = await upload(c, h, CSV)
    assert r.status_code == 201, r.text
    preview = r.json()
    imp = preview["import_id"]
    assert preview["status"] == "preview"
    assert preview["needs"] == ["client"]
    assert (preview["rows_ok"], preview["rows_rejected"]) == (3, 1)
    assert preview["errors"] == [{"row": 5, "column": "Spend", "value": "oops", "problem": "not a number: 'oops'"}]
    assert {x["campaign"]: x["new"] for x in preview["campaigns"]} == {"Diwali Search": True, "Diwali Social": True}
    # Nothing saved yet.
    assert (await c.get("/chat/data/summary", headers=h)).json()["daily_rows"] == 0

    r = await c.post(f"/chat/data/imports/{imp}/commit", json={}, headers=h)
    assert r.status_code == 422 and "client" in r.json()["detail"]
    r = await c.post(f"/chat/data/imports/{imp}/commit", json={"client_name": "Acme Foods"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == {
        "daily_rows": 3,
        "new_clients": 1,
        "new_campaigns": 2,
        "rows_rejected": 1,
        "extra_fields": 0,  # the file has only the core columns
        "new_fields": 0,
        "level": "Campaign",  # one row per campaign per day: no breakdowns
        "detail_rows": 0,
        "campaign_days_kept": 0,
        "client_name": "Acme Foods",
        "platform": None,
    }
    assert (await c.post(f"/chat/data/imports/{imp}/commit", json={"client_name": "X"}, headers=h)).status_code == 422

    summary = (await c.get("/chat/data/summary", headers=h)).json()
    assert (summary["clients"], summary["campaigns"], summary["daily_rows"]) == (1, 2, 3)
    assert summary["total_spend"] == pytest.approx(3500.5)
    assert summary["assistant_reads_this_data"] is True
    camps = {x["name"]: x for x in (await c.get("/chat/data/campaigns", headers=h)).json()["campaigns"]}
    assert camps["Diwali Social"]["platform"] == "meta"
    history = (await c.get("/chat/data/imports", headers=h)).json()["imports"]
    assert history[0]["status"] == "imported" and history[0]["by"] == "Priya"

    # Importing a corrected file again replaces those days instead of adding to them.
    fixed = CSV.replace("oops", "600").replace("1000.50", "1100")
    r = await upload(c, h, fixed)
    assert {x["campaign"]: x["new"] for x in r.json()["campaigns"]} == {"Diwali Search": False, "Diwali Social": False}
    r = await c.post(
        f"/chat/data/imports/{r.json()['import_id']}/commit", json={"client_name": "acme foods"}, headers=h
    )
    assert r.json()["imported"]["new_clients"] == 0 and r.json()["imported"]["daily_rows"] == 4
    summary = (await c.get("/chat/data/summary", headers=h)).json()
    assert summary["daily_rows"] == 4 and summary["total_spend"] == pytest.approx(1100 + 2000 + 500 + 600)


async def test_remap_a_column_the_importer_did_not_recognise(make_app):
    c, _, _ = await make_app()
    h = who(uuid.uuid4())
    r = await upload(c, h, "Date,Campaign,Client,Channel,Investment\n2026-11-01,A,Nova,Meta,250\n")
    preview = r.json()
    assert preview["missing_required"] == ["spend"] and preview["blocking"]
    imp = preview["import_id"]
    r = await c.post(f"/chat/data/imports/{imp}/commit", json={}, headers=h)
    assert r.status_code == 422
    r = await c.put(f"/chat/data/imports/{imp}/mapping", json={"mapping": {"spend": "Investment"}}, headers=h)
    assert r.status_code == 200 and r.json()["blocking"] is None and r.json()["totals"]["spend"] == 250
    r = await c.put(f"/chat/data/imports/{imp}/mapping", json={"mapping": {"spend": "Nope"}}, headers=h)
    assert r.status_code == 422
    r = await c.put(f"/chat/data/imports/{imp}/mapping", json={"mapping": {"budget": "Investment"}}, headers=h)
    assert r.status_code == 422
    assert (await c.post(f"/chat/data/imports/{imp}/commit", json={}, headers=h)).status_code == 200


async def test_unreadable_upload_and_size_limits(make_app, settings):
    c, _, _ = await make_app()
    h = who(uuid.uuid4())
    r = await upload(c, h, b"%PDF-1.4", "report.pdf")
    assert r.status_code == 422 and ".csv or .xlsx" in r.json()["detail"]
    # Bigger than the normal 256 KB request limit, but allowed for imports.
    rows = "".join(f"2026-11-{d:02d},Campaign {i},{i}.25\n" for i in range(400) for d in range(1, 29))
    big = "Date,Campaign,Spend\n" + rows
    assert len(big) > settings.max_request_bytes
    r = await upload(c, h, big)
    assert r.status_code == 201 and r.json()["daily_rows"] == 400 * 28
    settings.data_import_max_bytes = 1000
    c2, _, _ = await make_app()
    assert (await upload(c2, h, big)).status_code == 413
    # The larger limit applies only to the upload itself.
    huge_json = {"name": "x" * (settings.max_request_bytes + 10)}
    assert (await c.post("/chat/data/clients", json=huge_json, headers=h)).status_code == 413


async def test_manual_entry_and_roles(make_app):
    c, _, _ = await make_app()
    org = uuid.uuid4()
    planner, admin, member = who(org), who(org, "org_admin,planner"), who(org, "member")

    r = await c.post("/chat/data/clients", json={"name": "Nova Fitness"}, headers=planner)
    assert r.status_code == 201
    client_id = r.json()["client_id"]
    assert (await c.post("/chat/data/clients", json={"name": "nova  fitness"}, headers=planner)).status_code == 422

    body = {
        "client_id": client_id,
        "name": "New Year Leads",
        "platform": "meta",
        "budget": "120000",
        "flight_start": "2026-11-15",
        "flight_end": "2026-12-31",
    }
    r = await c.post("/chat/data/campaigns", json=body, headers=planner)
    assert r.status_code == 201, r.text
    camp = r.json()
    assert (camp["budget"], camp["status"]) == (120000, "active")
    bad = {**body, "name": "Other", "flight_end": "2026-11-01"}
    assert (await c.post("/chat/data/campaigns", json=bad, headers=planner)).status_code == 422
    r = await c.patch(f"/chat/data/campaigns/{camp['campaign_id']}", json={"status": "paused"}, headers=planner)
    assert r.json()["status"] == "paused" and r.json()["budget"] == 120000

    day = {"spend": "1500.75", "impressions": 9000, "clicks": 120, "conversions": 6, "revenue": 4000}
    r = await c.put(f"/chat/data/campaigns/{camp['campaign_id']}/daily/2026-11-20", json=day, headers=planner)
    assert r.status_code == 200 and r.json()["spend"] == 1500.75
    r = await c.get(f"/chat/data/campaigns/{camp['campaign_id']}/daily", headers=member)
    assert r.json()["days"] == [
        {"day": "2026-11-20", "impressions": 9000, "clicks": 120, "spend": 1500.75, "conversions": 6, "revenue": 4000}
    ]

    # Members can read but not change; planners can't delete clients or wipe everything.
    assert (await c.get("/chat/data/summary", headers=member)).json()["can_edit"] is False
    assert (await c.post("/chat/data/clients", json={"name": "X"}, headers=member)).status_code == 403
    assert (await upload(c, member, CSV)).status_code == 403
    assert (await c.delete(f"/chat/data/clients/{client_id}", headers=planner)).status_code == 403
    assert (await c.delete("/chat/data/all", headers=planner)).status_code == 403
    r = await c.delete(f"/chat/data/clients/{client_id}", headers=admin)
    assert r.json() == {"campaigns": 1, "daily_rows": 1}
    assert (await c.get("/chat/data/summary", headers=admin)).json()["campaigns"] == 0


async def test_one_org_never_sees_another_orgs_data(make_app):
    c, _, _ = await make_app()
    a, b = who(uuid.uuid4(), "org_admin,planner"), who(uuid.uuid4(), "org_admin,planner")
    assert (await c.post("/chat/data/sample", headers=a)).status_code == 200
    imp = (await upload(c, a, CSV)).json()["import_id"]

    assert (await c.get("/chat/data/summary", headers=b)).json()["daily_rows"] == 0
    assert (await c.get("/chat/data/campaigns", headers=b)).json()["campaigns"] == []
    assert (await c.get("/chat/data/imports", headers=b)).json()["imports"] == []
    for method, path, body in [
        ("GET", f"/chat/data/imports/{imp}", None),
        ("PUT", f"/chat/data/imports/{imp}/mapping", {"mapping": {}}),
        ("POST", f"/chat/data/imports/{imp}/commit", {"client_name": "x"}),
        ("DELETE", f"/chat/data/imports/{imp}", None),
        ("GET", "/chat/data/campaigns/cmp_101/daily", None),
        ("PATCH", "/chat/data/campaigns/cmp_101", {"status": "paused"}),
        ("PUT", "/chat/data/campaigns/cmp_101/daily/2026-11-01", {"spend": 1}),
        ("DELETE", "/chat/data/campaigns/cmp_101", None),
        ("PATCH", "/chat/data/clients/cl_acme", {"name": "pwned"}),
        ("DELETE", "/chat/data/clients/cl_acme", None),
    ]:
        r = await c.request(method, path, json=body, headers=b)
        assert r.status_code == 404, f"{method} {path} returned {r.status_code} for another org"
    # Org A's data is untouched, and org B can load its own copy of the sample.
    assert (await c.get("/chat/data/summary", headers=a)).json()["campaigns"] == 4
    assert (await c.post("/chat/data/sample", headers=b)).status_code == 200
    assert (await c.post("/chat/data/sample", headers=b)).status_code == 422  # not over existing data
    assert (await c.delete("/chat/data/all", headers=b)).json()["campaigns"] == 4
    assert (await c.get("/chat/data/summary", headers=a)).json()["campaigns"] == 4


async def test_chat_answers_from_the_imported_data(make_app, settings):
    turns = [
        FakeTurn(tool_calls=[("list_clients", {})]),
        FakeTurn("You have no data yet."),
        FakeTurn(
            tool_calls=[
                ("list_clients", {}),
                (
                    "get_campaign_performance",
                    {
                        "client_id": "CLIENT",
                        "date_from": "2026-11-01",
                        "date_to": "2026-11-02",
                        "breakdown": "platform",
                    },
                ),
            ]
        ),
        FakeTurn("Here are the results."),
    ]
    c, model, _ = await make_app(turns)
    org = uuid.uuid4()
    h = who(org, "org_admin,planner")
    staff = who(uuid.uuid4(), "agencyos_staff")
    await c.put(f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True, "currency": "INR"}, headers=staff)
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]

    # Before any data: the tool says so, so the assistant can point the user to the Data tab.
    await c.post(f"/chat/conversations/{conv}/messages", json={"text": "my clients?"}, headers=h)
    first = json.loads(model.requests[1]["messages"][-1]["content"])
    assert first["rows"] == [] and "Data tab" in first["note"]

    imp = (await upload(c, h, CSV.replace("oops", "600"))).json()["import_id"]
    await c.post(f"/chat/data/imports/{imp}/commit", json={"client_name": "Acme Foods"}, headers=h)
    client_id = (await c.get("/chat/data/clients", headers=h)).json()["clients"][0]["client_id"]
    model.turns[0].tool_calls[1][1]["client_id"] = client_id

    await c.post(f"/chat/conversations/{conv}/messages", json={"text": "how did Acme do?"}, headers=h)
    tool_msgs = [m for m in model.requests[3]["messages"] if m.get("role") == "tool"]
    perf = json.loads(tool_msgs[-1]["content"])
    assert perf["currency"] == "INR"
    assert perf["totals"]["spend"] == pytest.approx(1000.5 + 2000 + 500 + 600)
    assert perf["totals"]["impressions"] == 46000
    by_platform = {r["platform"]: r for r in perf["rows"]}
    assert by_platform["google_ads"]["clicks"] == 500 and by_platform["meta"]["spend"] == 1100
    assert by_platform["google_ads"]["roas"] == round(12000 / 3000.5, 2)
    assert perf["data_as_of"]


async def test_store_adapter_pacing_details_and_confirmed_writes(make_app, engine):
    c, _, app = await make_app()
    org = uuid.uuid4()
    h = who(org)
    await c.post("/chat/data/sample", headers=h)
    api = app.state.services.product_api
    ctx = ToolContext(org_id=org, user_id=uuid.uuid4(), request_id="t", org_currency="INR", org_timezone="Asia/Kolkata")

    details = await api.call(ctx, "get_campaign_details", {"campaign_id": "cmp_101"})
    assert details["name"] == "Acme Diwali Search" and details["budget"] == 300000
    pacing = await api.call(ctx, "get_budget_pacing", {"campaign_id": "cmp_101"})
    assert pacing["total_days"] == 30 and pacing["spend_to_date"] > 0

    result = await api.write(ctx, "update_campaign_budget", {"campaign_id": "cmp_101", "new_budget": 330000}, "k1")
    assert result["campaign"]["budget"] == 330000
    # A retry with the same key changes nothing again and returns the first result.
    await c.patch("/chat/data/campaigns/cmp_101", json={"budget": "1"}, headers=h)
    again = await api.write(ctx, "update_campaign_budget", {"campaign_id": "cmp_101", "new_budget": 999}, "k1")
    assert again == result
    assert (await api.call(ctx, "get_campaign_details", {"campaign_id": "cmp_101"}))["budget"] == 1
    await api.write(ctx, "pause_campaign", {"campaign_id": "cmp_101"}, "k2")
    assert (await api.call(ctx, "list_campaigns", {"status": "paused"}))["rows"][0]["campaign_id"] in (
        "cmp_101",
        "cmp_202",
    )
    other = ToolContext(org_id=uuid.uuid4(), user_id=uuid.uuid4(), request_id="t")
    from chat_service.tools.registry import ToolInputError

    with pytest.raises(ToolInputError):
        await api.call(other, "get_campaign_details", {"campaign_id": "cmp_101"})
