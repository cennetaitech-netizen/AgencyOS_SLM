"""Keeping every column of an export: field types and rules, the catalogue, charts and the chat on extra fields."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from chat_service.api.app import create_app
from chat_service.data.fields import Catalogue, Combiner, FieldDef, field_key, infer, parse_value
from chat_service.data.importer import check, read_table
from chat_service.llm.fake import FakeModelClient, FakeTurn

# A Google Ads campaign report with columns beyond the core five: impression share (with Google's "< 10%" and "--"),
# quality score, average CPC, reach, video views and a text column.
WIDE = """Campaign performance report
"1 November 2026 - 2 November 2026"
Day,Campaign,Account,Campaign type,Cost (INR),Impr.,Clicks,Conversions,Conv. value,Search impr. share,Search lost IS (budget),Quality score,Avg. CPC,Reach,Video views,Phone calls
01/11/2026,Brand,Acme,Search,"1,000.00",10000,500,20,"8,000.00",45.50%,< 10%,7,2.00,8000,0,3
02/11/2026,Brand,Acme,Search,"3,000.00",30000,1500,60,"24,000.00",60.00%,12.00%,8,2.00,20000,0,5
01/11/2026,Video,Acme,Video,500.00,20000,100,2,"1,000.00",--,--,--,5.00,15000,9000,0
02/11/2026,Video,Acme,Video,700.00,25000,140,3,"1,500.00",--,--,abc,5.00,18000,12000,0
"""


def who(org, roles="planner"):
    return {"X-Dev-User-Id": str(uuid.uuid4()), "X-Dev-Org-Id": str(org), "X-Dev-Roles": roles, "X-Dev-Name": "Priya"}


def parse_sse(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


# --------------------------------------------------------------------------- the importer, no database


def test_every_column_is_kept_with_its_type_and_rule():
    table = read_table(WIDE.encode(), "google.csv")
    result = check(table)
    assert result.errors == []
    fields = {fd.key: fd for _, fd, _ in result.extras}
    assert set(fields) == {
        "campaign_type",
        "search_impr_share",
        "search_lost_is_budget",
        "quality_score",
        "platform_cpc",
        "reach",
        "video_views",
        "phone_calls",
    }
    assert (fields["search_impr_share"].unit, fields["search_impr_share"].aggregation) == ("percent", "weighted_avg")
    assert fields["reach"].aggregation == "none" and fields["campaign_type"].unit == "text"
    assert (fields["phone_calls"].unit, fields["phone_calls"].aggregation) == ("count", "sum")  # worked out
    brand_1, brand_2, video_1, video_2 = sorted(result.rows, key=lambda r: (r.campaign_name, r.day))
    assert brand_1.extra["search_impr_share"] == 45.5
    assert brand_1.extra["search_lost_is_budget"] == 10  # "< 10%"
    assert brand_1.extra["campaign_type"] == "Search" and brand_1.extra["reach"] == 8000
    assert "search_impr_share" not in video_1.extra  # "--" means no value, not zero
    assert "quality_score" not in video_2.extra  # "abc" is left empty, the row is still imported
    assert any(w.startswith("Quality score: 1 value") for w in result.warnings)
    report = result.report()
    assert report["unmapped_columns"] == []
    by_key = {f["key"]: f for f in report["extra_fields"]}
    assert by_key["search_impr_share"]["filled"] == 2 and by_key["search_impr_share"]["column"] == "Search impr. share"
    assert by_key["reach"]["how"] == "can't be added up across days or campaigns"


def test_skipped_columns_are_not_kept():
    table = read_table(WIDE.encode(), "google.csv")
    skip = table.header.index("Phone calls")
    result = check(table, {"_skip": [skip]})
    assert "phone_calls" not in {fd.key for _, fd, _ in result.extras}
    assert result.report()["unmapped_columns"] == ["Phone calls"]
    assert result.saved_mapping()["_skip"] == [skip]
    assert all("phone_calls" not in r.extra for r in result.rows)


def test_rows_for_the_same_day_combine_by_each_fields_rule():
    csv = (
        "Date,Campaign,Spend,Impressions,Clicks,Search impression share,Reach,Video views,Bid strategy\n"
        "2026-11-01,A,100,1000,10,40%,500,10,Max clicks\n"
        "2026-11-01,A,300,3000,30,60%,900,20,Target CPA\n"
    )
    result = check(read_table(csv.encode(), "x.csv"))
    (row,) = result.rows
    assert row.extra["search_impr_share"] == 55  # (40×1000 + 60×3000) / 4000, weighted by impressions
    assert row.extra["video_views"] == 30
    assert "reach" not in row.extra  # two ad groups' reach can't be added: left empty for the day
    assert row.extra["bid_strategy"] == "Target CPA"  # latest value


def test_known_fields_and_inference():
    assert infer("Search Impr. share", []).key == "search_impr_share"
    assert infer("Avg. watch time / impr.", ["1.5", "2"]).aggregation == "weighted_avg"
    assert infer("Bounce rate", ["40%", "50%"]).unit == "percent"
    assert infer("Notes", ["good", "bad", "1"]).unit == "text"
    assert infer("Cost / store visit", ["10.5", "12"]) == FieldDef(
        "cost_store_visit", "Cost / store visit", "money", "weighted_avg", "impressions"
    )
    assert field_key("Spend") == "spend_x" and field_key("3s plays") == "f_3s_plays"
    assert parse_value("< 10%", "percent") == 10 and parse_value("--", "count") is None
    with pytest.raises(ValueError):
        parse_value("lots", "number")
    # A column seen before (under another header) keeps the catalogue's key and rule.
    cat = Catalogue(
        {"calls": FieldDef("calls", "Calls", "count", "sum")},
        {"phone calls": "calls"},
    )
    assert cat.resolve("Phone calls", ["1"]) == (FieldDef("calls", "Calls", "count", "sum"), False)
    assert cat.resolve("Leads", ["1"])[1] is True
    c = Combiner()
    fd = FieldDef("q", "Q", "number", "avg")
    c.add(fd, 4, {}, True)
    c.add(fd, 8, {}, False)
    assert c.result({"q": fd}) == {"q": 6}


# --------------------------------------------------------------------------- over HTTP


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


async def load(c, h, csv=WIDE, platform="google_ads", skip=None):
    r = await c.post("/chat/data/imports?filename=google.csv", content=csv.encode(), headers=h)
    assert r.status_code == 201, r.text
    imp = r.json()["import_id"]
    if skip:
        r = await c.put(f"/chat/data/imports/{imp}/mapping", json={"skip_columns": skip}, headers=h)
        assert r.status_code == 200, r.text
    r = await c.post(f"/chat/data/imports/{imp}/commit", json={"platform": platform}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def query(c, h, chart, d_from="2026-11-01", d_to="2026-11-02", status=200):
    r = await c.post(
        "/chat/data/query",
        json={"chart": chart, "range": {"preset": "custom", "date_from": d_from, "date_to": d_to}},
        headers=h,
    )
    assert r.status_code == status, r.text
    return r.json()


async def test_import_fills_the_catalogue_and_reimports_merge(make_app):
    c, _ = await make_app()
    org = uuid.uuid4()
    h = who(org)
    done = await load(c, h, skip=["Phone calls"])
    assert done["imported"]["new_fields"] == 7 and done["imported"]["extra_fields"] == 7

    listed = (await c.get("/chat/data/fields", headers=h)).json()
    assert listed["can_edit"] is True and [f["key"] for f in listed["core"]][:2] == ["spend", "impressions"]
    fields = {f["key"]: f for f in listed["fields"]}
    assert "phone_calls" not in fields
    assert fields["search_impr_share"]["aliases"] == ["Search impr. share"]
    assert fields["search_impr_share"]["platforms"] == ["google_ads"]
    assert fields["search_impr_share"]["how"] == "average weighted by impressions"

    # A second report for the same day, with impression share under Google's other header name and a new column:
    # core figures are replaced, extra fields merged (video views from the first file stay).
    second = (
        "Day,Campaign,Account,Cost (INR),Impr.,Clicks,Search impression share,Search top IS\n"
        "01/11/2026,Brand,Acme,1000,10000,500,50%,30%\n"
    )
    done = await load(c, h, second)
    assert done["imported"]["new_fields"] == 1
    fields = {f["key"]: f for f in (await c.get("/chat/data/fields", headers=h)).json()["fields"]}
    assert fields["search_impr_share"]["aliases"] == ["Search impr. share", "Search impression share"]
    table = await query(
        c,
        h,
        {"kind": "table", "group": "campaign", "fields": ["search_impr_share", "search_top_is", "quality_score"]},
        d_to="2026-11-01",
    )
    brand = next(r for r in table["rows"] if r["name"] == "Brand")
    assert (brand["search_impr_share"], brand["search_top_is"], brand["quality_score"]) == (50, 30, 7)
    assert table["column_labels"]["search_top_is"] == "Search top IS"
    assert table["column_units"]["search_impr_share"] == "percent"


async def test_charts_follow_each_fields_rule(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    await load(c, h)

    share = await query(c, h, {"kind": "number", "metric": "search_impr_share"})
    assert share["value"] == round((45.5 * 10000 + 60 * 30000) / 40000, 4)  # weighted by impressions
    assert (share["unit"], share["metric_label"], share["how"]) == (
        "percent",
        "Search impr. share",
        "average weighted by impressions",
    )
    views = await query(c, h, {"kind": "number", "metric": "video_views"})
    assert views["value"] == 21000

    # Reach can't be added across days: a value per campaign-day, none for the two days together.
    reach = await query(c, h, {"kind": "line", "metric": "reach", "split_by": "platform"})
    assert reach["series"][0]["values"] == [None, None]  # two campaigns on each day
    one = await query(c, h, {"kind": "bar", "metric": "reach", "group": "campaign"}, d_to="2026-11-01")
    assert {b["name"]: b["value"] for b in one["bars"]} == {"Video": 15000, "Brand": 8000}
    both = await query(c, h, {"kind": "bar", "metric": "reach", "group": "campaign"})
    assert [b["value"] for b in both["bars"]] == [None, None]

    qs = await query(c, h, {"kind": "line", "metric": "quality_score", "group": "day"})
    assert qs["series"][0]["values"] == [7, 8]  # Video has no quality score: Brand's alone

    await query(c, h, {"kind": "number", "metric": "frequency_x"}, status=404)
    await query(c, h, {"kind": "number", "metric": "campaign_type"}, status=422)  # text
    await query(c, h, {"kind": "number", "metric": "Bad-Key"}, status=422)
    r = await c.patch("/chat/data/fields/video_views", json={"hidden": True}, headers=h)
    assert r.status_code == 200 and r.json()["hidden"] is True
    await query(c, h, {"kind": "number", "metric": "video_views"}, status=422)


async def test_field_edits_roles_and_isolation(make_app):
    c, _ = await make_app()
    org = uuid.uuid4()
    planner, member, outsider = who(org), who(org, "member"), who(uuid.uuid4(), "org_admin")
    await load(c, planner)

    assert (await c.get("/chat/data/fields", headers=member)).json()["can_edit"] is False
    assert (await c.patch("/chat/data/fields/reach", json={"label": "R"}, headers=member)).status_code == 403
    r = await c.patch(
        "/chat/data/fields/phone_calls",
        json={"label": "Calls from ads", "aggregation": "weighted_avg", "description": "From call extensions"},
        headers=planner,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["label"], r.json()["weight"], r.json()["description"]) == (
        "Calls from ads",
        "impressions",
        "From call extensions",
    )
    bad = await c.patch("/chat/data/fields/phone_calls", json={"unit": "text"}, headers=planner)
    assert bad.status_code == 422 and "stays" in bad.json()["detail"]
    bad = await c.patch("/chat/data/fields/campaign_type", json={"aggregation": "sum"}, headers=planner)
    assert bad.status_code == 422

    # Another organisation sees none of it.
    assert (await c.get("/chat/data/fields", headers=outsider)).json()["fields"] == []
    assert (await c.patch("/chat/data/fields/reach", json={"label": "x"}, headers=outsider)).status_code == 404
    await query(c, outsider, {"kind": "number", "metric": "reach"}, status=404)
    # Deleting all data removes the catalogue too.
    assert (await c.delete("/chat/data/all", headers=who(org, "org_admin"))).status_code == 200
    assert (await c.get("/chat/data/fields", headers=planner)).json()["fields"] == []


async def test_chat_finds_and_uses_extra_fields(make_app):
    dates = {"date_from": "2026-11-01", "date_to": "2026-11-02"}
    turns = [
        FakeTurn(tool_calls=[("find_fields", {"query": "impression share"})]),
        FakeTurn(
            tool_calls=[
                ("get_metrics", {"fields": ["search_impr_share", "spend"], "breakdown": "campaign", **dates}),
                ("show_chart", {"kind": "line", "metric": "search_impr_share", "group": "day", **dates}),
            ]
        ),
        FakeTurn("Search impression share rose from 45.5% to 60% over the two days."),
    ]
    c, model = await make_app(turns)
    org = uuid.uuid4()
    h = who(org, "org_admin,planner")
    staff = who(uuid.uuid4(), "agencyos_staff")
    await c.put(f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True, "currency": "INR"}, headers=staff)
    await load(c, h)
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]

    r = await c.post(f"/chat/conversations/{conv}/messages", json={"text": "how is impression share?"}, headers=h)
    events = parse_sse(r.text)
    assert dict(events)["message.end"]["quality_flags"] == {}
    tools = {t["function"]["name"] for t in model.requests[0]["tools"]}
    assert {"find_fields", "get_metrics", "show_chart"} <= tools

    # The fake model keeps one message list for the whole answer: find_fields, get_metrics, show_chart in order.
    tool_msgs = [json.loads(m["content"]) for m in model.requests[-1]["messages"] if m.get("role") == "tool"]
    found, metrics, _chart = tool_msgs
    found_keys = {f["key"]: f for f in found["fields"]}
    assert {"search_impr_share", "search_lost_is_budget"} <= set(found_keys)  # Google's other name matches too
    assert found_keys["search_impr_share"]["how_it_adds_up"] == "average weighted by impressions"
    assert "video_views" not in found_keys

    assert metrics["currency"] == "INR" and metrics["data_as_of"]
    assert metrics["totals"]["spend"] == 5200
    assert {row["campaign"]: row["search_impr_share"] for row in metrics["rows"]} == {
        "Brand": round((45.5 * 10000 + 60 * 30000) / 40000, 4),
        "Video": None,
    }
    chart = dict(events)["chart"]
    assert chart["metric"] == "search_impr_share" and chart["series"][0]["values"] == [45.5, 60]
