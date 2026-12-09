"""Charts and dashboards: the query engine, saved dashboards, roles, isolation, and charts in chat answers."""

from __future__ import annotations

import json
import uuid
from datetime import date

import httpx
import pytest

from chat_service.api.app import create_app
from chat_service.data.charts import Charts, RangeSpec
from chat_service.llm.fake import FakeModelClient, FakeTurn

CSV = (
    "Date,Client,Campaign,Platform,Spend,Impressions,Clicks,Conversions,Revenue\n"
    "2026-11-01,Acme Foods,Diwali Search,Google Ads,1000,10000,200,10,5000\n"
    "2026-11-03,Acme Foods,Diwali Search,Google Ads,3000,30000,600,30,12000\n"
    "2026-11-01,Acme Foods,Diwali Social,Meta,500,8000,100,0,0\n"
    "2026-11-02,Acme Foods,Diwali Social,Meta,700,9000,120,7,2100\n"
    "2026-11-02,Nova Fitness,New Year Leads,Meta,200,4000,50,2,0\n"
)


def who(org, roles="planner"):
    return {"X-Dev-User-Id": str(uuid.uuid4()), "X-Dev-Org-Id": str(org), "X-Dev-Roles": roles, "X-Dev-Name": "Priya"}


def parse_sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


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


async def load(c, h, csv=CSV):
    r = await c.post("/chat/data/imports?filename=r.csv", content=csv.encode(), headers=h)
    assert r.status_code == 201, r.text
    r = await c.post(f"/chat/data/imports/{r.json()['import_id']}/commit", json={}, headers=h)
    assert r.status_code == 200, r.text
    return {x["name"]: x["client_id"] for x in (await c.get("/chat/data/clients", headers=h)).json()["clients"]}


def custom(d_from, d_to):
    return {"preset": "custom", "date_from": d_from, "date_to": d_to}


async def query(c, h, chart, rng=None, client_id=None, status=200):
    body = {"chart": chart, "range": rng or custom("2026-11-01", "2026-11-03")}
    if client_id:
        body["client_id"] = client_id
    r = await c.post("/chat/data/query", json=body, headers=h)
    assert r.status_code == status, r.text
    return r.json()


async def test_number_line_bar_and_table(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    clients = await load(c, h)
    # A client's ID given as the campaign gets an error that says so (models sometimes mix them up).
    mixed = await query(c, h, {"kind": "number", "campaign_id": clients["Acme Foods"]}, status=404)
    assert "is a client ID" in mixed["detail"]

    n = await query(c, h, {"kind": "number", "metric": "spend"}, custom("2026-11-02", "2026-11-03"))
    assert (n["value"], n["previous"]) == (3900, 1500)  # 11–2 and 11–3 against 11–1 alone
    assert (n["previous_from"], n["previous_to"]) == ("2026-10-31", "2026-11-01")
    assert n["change_pct"] == 160.0 and n["up_is_good"] is None and n["title"] == "Spend"

    # CPA is total spend over total conversions for the period, not an average of daily CPAs.
    cpa = await query(c, h, {"kind": "number", "metric": "cpa"})
    assert cpa["value"] == round(5400 / 49, 2)

    # Daily line, one line per platform, with a zero on days a platform has nothing stored.
    line = await query(c, h, {"kind": "line", "metric": "spend", "split_by": "platform"})
    assert line["grain"] == "day" and line["x"] == ["2026-11-01", "2026-11-02", "2026-11-03"]
    assert [(s["key"], s["values"]) for s in line["series"]] == [
        ("google_ads", [1000, 0, 3000]),
        ("meta", [500, 900, 0]),
    ]
    assert line["title"] == "Spend by day and platform"
    # CPA per day for one client.
    cpa_line = await query(c, h, {"kind": "line", "metric": "cpa", "client_id": clients["Acme Foods"]})
    assert cpa_line["series"][0]["values"] == [round(1500 / 10, 2), 100.0, 100.0]
    assert cpa_line["title"] == "CPA by day · Acme Foods"

    bars = await query(c, h, {"kind": "bar", "metric": "spend", "group": "client"})
    assert [(b["name"], b["value"]) for b in bars["bars"]] == [("Acme Foods", 5200), ("Nova Fitness", 200)]
    plat = await query(c, h, {"kind": "bar", "metric": "roas", "group": "platform"})
    assert [(b["name"], b["value"]) for b in plat["bars"]] == [("Google Ads", 4.25), ("Meta", round(2100 / 1400, 2))]

    table = await query(c, h, {"kind": "table", "group": "campaign"})
    assert [r["name"] for r in table["rows"]] == ["Diwali Search", "Diwali Social", "New Year Leads"]
    assert table["totals"]["spend"] == 5400 and table["rows"][1]["cpa"] == round(1200 / 7, 2)
    assert table["currency"] == "USD" and table["data_as_of"]


async def test_long_ranges_switch_to_weeks_and_bars_fold_into_other(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    rows = ["Date,Client,Campaign,Platform,Spend,Impressions,Clicks,Conversions,Revenue"]
    rows += [f"2026-11-01,Acme,Camp {i:02d},Meta,{100 * (i + 1)},1000,10,1,0" for i in range(13)]
    rows += ["2026-08-03,Acme,Camp 00,Meta,50,500,5,1,0"]
    await load(c, h, "\n".join(rows) + "\n")

    weekly = await query(c, h, {"kind": "line", "metric": "spend"}, custom("2026-08-03", "2026-11-08"))
    assert weekly["grain"] == "week" and weekly["x"][0] == "2026-08-03" and weekly["x"][-1] == "2026-11-02"
    values = dict(zip(weekly["x"], weekly["series"][0]["values"], strict=True))
    assert values["2026-08-03"] == 50 and values["2026-10-26"] == 9100  # 1 November is a Sunday

    bars = await query(c, h, {"kind": "bar", "metric": "cpa", "group": "campaign"}, custom("2026-11-01", "2026-11-01"))
    assert len(bars["bars"]) == 11
    assert (bars["bars"][0]["name"], bars["bars"][0]["value"]) == ("Camp 12", 1300)
    other = bars["bars"][-1]
    assert other["name"] == "Other (3)" and other["other"] is True
    assert other["value"] == round((100 + 200 + 300) / 3, 2)  # spend over conversions of the three left over


async def test_preset_ranges():
    charts = Charts(None)  # type: ignore[arg-type]
    today = date(2026, 11, 26)
    org = uuid.uuid4()
    got = {p: await charts._range(None, org, RangeSpec(preset=p), today) for p in ("last_7_days", "this_month")}
    assert got["last_7_days"] == (date(2026, 11, 19), date(2026, 11, 25))  # whole days, not today
    assert got["this_month"] == (date(2026, 11, 1), today)
    assert await charts._range(None, org, RangeSpec(preset="last_month"), date(2026, 3, 5)) == (
        date(2026, 2, 1),
        date(2026, 2, 28),
    )


async def test_bad_charts_are_refused(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    await query(c, h, {"kind": "bar", "group": "day"}, status=422)
    await query(c, h, {"kind": "bar", "split_by": "platform"}, status=422)
    await query(c, h, {"kind": "number", "metric": "frequency"}, status=404)  # not a field this org has
    await query(c, h, {"kind": "number"}, custom("2026-11-05", "2026-11-01"), status=422)
    await query(c, h, {"kind": "number", "client_id": "cl_nobody"}, status=404)
    empty = await query(c, h, {"kind": "number"})
    assert empty["value"] == 0 and "No results" in empty["note"]


async def test_dashboards_roles_and_isolation(make_app):
    c, _ = await make_app()
    org = uuid.uuid4()
    planner, member, outsider = who(org), who(org, "member"), who(uuid.uuid4(), "org_admin")
    clients = await load(c, planner)

    r = await c.post("/chat/dashboards", json={"name": "Overview", "starter": True}, headers=planner)
    assert r.status_code == 201, r.text
    dash = r.json()
    did = dash["dashboard_id"]
    assert len(dash["tiles"]) == 9 and all(t["id"] for t in dash["tiles"])
    default_range = {"preset": "last_30_days", "date_from": None, "date_to": None}
    assert dash["filters"] == {"range": default_range, "client_id": None}

    # Members can open dashboards and run their tiles, but not change them.
    listed = (await c.get("/chat/dashboards", headers=member)).json()
    assert listed["can_edit"] is False and listed["dashboards"][0]["tiles"] == 9
    assert (await c.get(f"/chat/dashboards/{did}", headers=member)).status_code == 200
    assert (await c.post("/chat/dashboards", json={"name": "Mine"}, headers=member)).status_code == 403
    assert (await c.post(f"/chat/dashboards/{did}/tiles", json={"kind": "number"}, headers=member)).status_code == 403

    # A chart pinned from the chat lands at the end; tiles can be reordered or removed; filters saved.
    tile = {"kind": "line", "metric": "conversions", "client_id": clients["Acme Foods"], "title": "Acme conversions"}
    r = await c.post(f"/chat/dashboards/{did}/tiles", json=tile, headers=planner)
    assert r.status_code == 201 and r.json()["tiles"][-1]["title"] == "Acme conversions"
    tiles = r.json()["tiles"]
    patch = {
        "name": "Acme overview",
        "tiles": [tiles[-1], tiles[0]],
        "filters": {"range": custom("2026-11-01", "2026-11-03"), "client_id": clients["Acme Foods"]},
    }
    r = await c.patch(f"/chat/dashboards/{did}", json=patch, headers=planner)
    assert r.status_code == 200, r.text
    assert [t["id"] for t in r.json()["tiles"]] == [tiles[-1]["id"], tiles[0]["id"]]
    assert r.json()["name"] == "Acme overview" and r.json()["filters"]["client_id"] == clients["Acme Foods"]
    bad = await c.patch(f"/chat/dashboards/{did}", json={"tiles": [{"kind": "bar", "group": "day"}]}, headers=planner)
    assert bad.status_code == 422

    # The dashboard's client filter applies to tiles without a client of their own.
    spend = await query(c, planner, {"kind": "number"}, client_id=clients["Nova Fitness"])
    assert spend["value"] == 200 and spend["scope"] == "Nova Fitness"

    # Another organisation sees none of it.
    assert (await c.get("/chat/dashboards", headers=outsider)).json()["dashboards"] == []
    assert (await c.get(f"/chat/dashboards/{did}", headers=outsider)).status_code == 404
    assert (await c.delete(f"/chat/dashboards/{did}", headers=outsider)).status_code == 404
    assert (await query(c, outsider, {"kind": "number"}))["value"] == 0

    assert (await c.delete(f"/chat/dashboards/{did}", headers=planner)).status_code == 204
    assert (await c.get(f"/chat/dashboards/{did}", headers=planner)).status_code == 404


async def test_too_many_tiles(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    did = (await c.post("/chat/dashboards", json={"name": "Big"}, headers=h)).json()["dashboard_id"]
    r = await c.patch(f"/chat/dashboards/{did}", json={"tiles": [{"kind": "number"}] * 24}, headers=h)
    assert r.status_code == 200
    r = await c.post(f"/chat/dashboards/{did}/tiles", json={"kind": "number"}, headers=h)
    assert r.status_code == 422 and "24 tiles" in r.json()["detail"]


async def test_chat_shows_a_chart_and_keeps_it_with_the_answer(make_app):
    turns = [
        FakeTurn(
            tool_calls=[
                (
                    "show_chart",
                    {
                        "kind": "line",
                        "metric": "spend",
                        "split_by": "platform",
                        "date_from": "2026-11-01",
                        "date_to": "2026-11-03",
                    },
                )
            ]
        ),
        FakeTurn("Google Ads spend peaked on 3 November at 3000, 4000 in all."),
    ]
    c, model = await make_app(turns)
    org = uuid.uuid4()
    h = who(org, "org_admin,planner")
    staff = who(uuid.uuid4(), "agencyos_staff")
    await c.put(f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True, "currency": "INR"}, headers=staff)
    await load(c, h)
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]

    r = await c.post(f"/chat/conversations/{conv}/messages", json={"text": "chart my spend by platform"}, headers=h)
    events = parse_sse(r.text)
    names = [e for e, _ in events]
    assert names.index("chart") < names.index("message.end")
    chart = dict(events)["chart"]
    assert chart["kind"] == "line" and chart["currency"] == "INR"
    assert [s["values"] for s in chart["series"]] == [[1000, 0, 3000], [500, 900, 0]]
    # 3000 is in the chart's figures, and the total 4000 in the summary the model was given
    assert dict(events)["message.end"]["quality_flags"] == {}

    # The model gets a summary of the chart the user sees, not the widget's data (which models paste into answers).
    tool_msg = [m for m in model.requests[1]["messages"] if m.get("role") == "tool"][-1]
    seen = json.loads(tool_msg["content"])
    assert "displayed under your answer" in seen["shown_to_user"]
    assert not {"x", "spec", "kind", "scope"} & seen.keys()
    google = seen["series"][0]
    assert google["highest"] == {"date": "2026-11-03", "value": 3000} and google["total"] == 4000
    assert google["points_with_no_results"] == 1
    assert "values" not in google
    assert "show_chart" in [t["function"]["name"] for t in model.requests[0]["tools"]]

    # Reopening the chat brings the chart back with the answer.
    msgs = (await c.get(f"/chat/conversations/{conv}/messages", headers=h)).json()["messages"]
    answer = msgs[-1]
    assert answer["role"] == "assistant" and answer["attachments"][0]["type"] == "chart"
    assert answer["attachments"][0]["series"][1]["key"] == "meta"
    assert msgs[0]["attachments"] == []


async def test_chart_tool_reports_bad_requests_to_the_model(make_app):
    dates = {"date_from": "2026-11-01", "date_to": "2026-11-03"}
    turns = [
        FakeTurn(
            tool_calls=[
                ("show_chart", {"kind": "bar", "metric": "spend", "group": "day", **dates}),
                ("show_chart", {"kind": "number", "metric": "spend", "client_id": "cl_x", **dates}),
            ]
        ),
        FakeTurn("Sorry."),
    ]
    c, model = await make_app(turns)
    org = uuid.uuid4()
    h = who(org, "org_admin,planner")
    staff = who(uuid.uuid4(), "agencyos_staff")
    await c.put(f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True}, headers=staff)
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]
    r = await c.post(f"/chat/conversations/{conv}/messages", json={"text": "chart"}, headers=h)
    assert "chart" not in [e for e, _ in parse_sse(r.text)]
    errors = [json.loads(m["content"])["error"] for m in model.requests[1]["messages"] if m.get("role") == "tool"]
    assert "grouped by campaign, client or platform" in errors[0]
    assert "not found" in errors[1] and "list_clients" in errors[1]


def test_chart_summary_for_the_model_by_kind():
    from chat_service.data.charts import chart_for_model

    base = {"title": "T", "metric_label": "Spend", "unit": "money", "currency": "INR", "metric": "spend"}
    number = chart_for_model({**base, "kind": "number", "value": 110, "previous": 100, "change_pct": 10.0})
    assert number["value"] == 110 and number["change_pct"] == 10.0 and "spec" not in number
    bars = [
        {"key": "a", "name": "Brand", "value": 5, "color": "x"},
        {"key": "__other__", "name": "Other (2)", "value": 1},
    ]
    bar = chart_for_model({**base, "kind": "bar", "bars": bars, "note": "No results are stored for this date range."})
    assert bar["bars"] == [{"name": "Brand", "value": 5}, {"name": "Other (2)", "value": 1}]
    assert bar["note"].startswith("No results")
    ratio = chart_for_model(
        {**base, "metric": "roas", "kind": "line", "grain": "day", "x": ["2026-11-01", "2026-11-02"],
         "series": [{"key": "all", "name": "ROAS", "values": [None, 2.5]}]}
    )  # fmt: skip
    assert ratio["series"][0]["last"] == {"date": "2026-11-02", "value": 2.5} and "total" not in ratio["series"][0]
