"""Levels and breakdowns below the campaign: keyword and device reports, campaign totals, no double counting."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from chat_service.api.app import create_app
from chat_service.data.importer import check, read_table
from chat_service.data.levels import clean_value, grain_of, pick_grain, series_slot
from chat_service.llm.fake import FakeModelClient, FakeTurn

# A Google Ads keyword report: one row per campaign × ad group × keyword × match type × day.
KEYWORDS = """Keyword report
"1 November 2026 - 2 November 2026"
Day,Campaign,Ad group,Keyword,Match type,Cost,Impr.,Clicks,Conversions,Conv. value,Quality score
01/11/2026,Brand,Core,zest shoes,Exact,100,1000,50,5,500,8
01/11/2026,Brand,Core,zest shoes,Phrase match,50,800,20,1,100,6
01/11/2026,Brand,Sale,zest sale,Broad,30,600,10,0,0,5
02/11/2026,Brand,Core,zest shoes,Exact,120,1200,60,6,600,8
02/11/2026,Brand,Sale,zest sale,Broad,40,700,12,1,90,5
"""
# A device report for the same campaign and days (the same spend, split another way).
DEVICES = """Day,Campaign,Device,Cost,Impressions,Clicks,Conversions
2026-11-01,Brand,Mobile phones,120,1500,55,4
2026-11-01,Brand,Computers,60,900,25,2
2026-11-02,Brand,Mobile phones,110,1300,50,5
2026-11-02,Brand,Tablets,50,600,22,2
"""


# --------------------------------------------------------------------------- the importer, no database


def test_a_keyword_report_is_kept_at_keyword_level_with_campaign_totals():
    result = check(read_table(KEYWORDS.encode(), "keywords.csv"))
    assert result.errors == []
    assert [k for _, k, _ in result.dims] == ["ad_group", "keyword", "match_type"]
    assert result.grain == "ad_group|keyword|match_type"
    assert len(result.detail) == 5 and len(result.rows) == 2
    assert {d.dims["match_type"] for d in result.detail} == {"Exact", "Phrase", "Broad"}  # "Phrase match" → Phrase
    day1 = result.rows[0]
    assert (day1.spend, day1.impressions, day1.conversions) == (180, 2400, 6)  # the campaign's day, added up
    assert day1.extra["quality_score"] == pytest.approx((8 * 1000 + 6 * 800 + 5 * 600) / 2400, abs=1e-4)
    report = result.report()
    assert report["level"] == "Ad group × Keyword × Match type"
    assert report["detail_rows"] == 5 and report["rows_combined"] == 0
    assert {b["key"]: b["values"] for b in report["breakdowns"]} == {"ad_group": 2, "keyword": 2, "match_type": 3}
    assert not any("added together" in w for w in result.warnings)


def test_unknown_text_columns_that_split_a_day_are_breakdowns_and_can_be_turned_off():
    csv = (
        "Date,Campaign,Spend,Impressions,Creative variant,Bid strategy type,Notes\n"
        "2026-11-01,A,100,1000,Red banner,Max clicks,ok\n"
        "2026-11-01,A,50,500,Blue banner,Target CPA,ok\n"
        "2026-11-02,A,80,800,Red banner,Target CPA,ok\n"
    )
    table = read_table(csv.encode(), "x.csv")
    result = check(table)
    assert [(k, auto) for _, k, auto in result.dims] == [("creative_variant", True)]
    # A known setting (bid strategy) and a column that never splits a day (notes) stay plain fields.
    assert {"bid_strategy", "notes"} <= {fd.key for _, fd, _ in result.extras}
    assert len(result.detail) == 3 and len(result.rows) == 2
    # Turned off, the rows for 1 November are added together as before.
    col = table.header.index("Creative variant")
    off = check(table, {"_not_dims": [col]})
    assert off.dims == [] and off.detail == [] and len(off.rows) == 2
    assert "creative_variant" in {fd.key for _, fd, _ in off.extras}
    assert off.saved_mapping()["_not_dims"] == [col]


def test_breakdown_helpers():
    assert clean_value("device", "Mobile phones") == clean_value("device", "mobile_app") == "Mobile"
    assert clean_value("device", "Computers") == "Desktop" and clean_value("gender", "f") == "Female"
    assert clean_value("age", "18 - 24") == "18-24" and clean_value("age", "65 and over") == "65+"
    assert clean_value("keyword", "  zest shoes ") == "zest shoes" and clean_value("keyword", "--") is None
    assert grain_of({"keyword", "ad_group"}) == "ad_group|keyword"
    grains = ["ad_group|keyword|match_type", "device", "ad_group|device"]
    assert pick_grain(grains, {"device"}) == "device"  # the smallest level that has it
    assert pick_grain(grains, {"ad_group"}) == "ad_group|device"
    assert pick_grain(grains, {"keyword", "device"}) is None
    assert series_slot("device", "Tablet") == 3 and series_slot("device", "Fridge") is None


# --------------------------------------------------------------------------- over HTTP


def who(org, roles="planner"):
    return {"X-Dev-User-Id": str(uuid.uuid4()), "X-Dev-Org-Id": str(org), "X-Dev-Roles": roles, "X-Dev-Name": "Priya"}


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


async def load(c, h, csv, name="report.csv"):
    r = await c.post(f"/chat/data/imports?filename={name}", content=csv.encode(), headers=h)
    assert r.status_code == 201, r.text
    r = await c.post(
        f"/chat/data/imports/{r.json()['import_id']}/commit",
        json={"client_name": "Acme", "platform": "google_ads"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    return r.json()["imported"]


async def query(c, h, chart, d_from="2026-11-01", d_to="2026-11-02", status=200):
    r = await c.post(
        "/chat/data/query",
        json={"chart": chart, "range": {"preset": "custom", "date_from": d_from, "date_to": d_to}},
        headers=h,
    )
    assert r.status_code == status, r.text
    return r.json()


async def test_keyword_and_device_reports_never_add_up_twice(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    done = await load(c, h, KEYWORDS)
    assert (done["level"], done["detail_rows"], done["daily_rows"]) == ("Ad group × Keyword × Match type", 5, 2)
    await load(c, h, DEVICES)

    # Campaign totals come from the first file and aren't doubled by the second.
    total = await query(c, h, {"kind": "number", "metric": "spend"})
    assert total["value"] == 340 and "level" not in total

    keywords = await query(c, h, {"kind": "bar", "metric": "spend", "group": "keyword"})
    assert [(b["name"], b["value"]) for b in keywords["bars"]] == [("zest shoes", 270), ("zest sale", 70)]
    assert keywords["level"] == "Ad group × Keyword × Match type" and keywords["title"] == "Spend by keyword"
    exact = await query(c, h, {"kind": "bar", "metric": "cpa", "group": "keyword", "filters": {"match_type": "Exact"}})
    assert [(b["name"], b["value"]) for b in exact["bars"]] == [("zest shoes", 20)]
    assert exact["scope"] == "Match type: Exact"

    devices = await query(c, h, {"kind": "bar", "metric": "spend", "group": "device"})
    assert {b["name"]: b["value"] for b in devices["bars"]} == {"Mobile": 230, "Desktop": 60, "Tablet": 50}
    assert devices["level"] == "Device"
    line = await query(c, h, {"kind": "line", "metric": "clicks", "split_by": "device"})
    assert [(s["name"], s["slot"], s["values"]) for s in line["series"]] == [
        ("Mobile", 1, [55, 50]),
        ("Desktop", 2, [25, 0]),
        ("Tablet", 3, [0, 22]),
    ]
    table = await query(c, h, {"kind": "table", "group": "ad_group", "fields": ["quality_score"]})
    rows = {r["name"]: r for r in table["rows"]}
    assert rows["Core"]["spend"] == 270 and rows["Core"]["quality_score"] == pytest.approx(
        (8 * 1000 + 6 * 800 + 8 * 1200) / 3000, abs=1e-4
    )

    # No report has keyword and device together: refused, with what is available.
    mixed = await query(c, h, {"kind": "bar", "group": "keyword", "filters": {"device": "Mobile"}}, status=422)
    assert "keyword" in mixed["detail"] and "Breakdowns available" in mixed["detail"]
    await query(c, h, {"kind": "line", "split_by": "keyword"}, status=422)  # too many values to give colours
    await query(c, h, {"kind": "bar", "group": "device", "filters": {"device": "Mobile"}}, status=422)

    fields = (await c.get("/chat/data/fields", headers=h)).json()
    dims = {f["key"]: f for f in fields["fields"] if f["is_dimension"]}
    assert set(dims) == {"ad_group", "keyword", "match_type", "device"}
    assert dims["device"]["aliases"] == ["Device"] and dims["device"]["how"].startswith("a breakdown")
    breakdowns = {b["key"]: b for b in fields["breakdowns"]}
    assert breakdowns["device"]["top_values"] == ["Mobile", "Desktop", "Tablet"]
    assert breakdowns["keyword"]["levels"] == ["Ad group × Keyword × Match type"]


async def test_campaign_figures_win_over_totals_from_finer_rows(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    await load(c, h, KEYWORDS)
    # A campaign-level import for 1 November replaces the total worked out from keywords...
    await load(c, h, "Date,Campaign,Spend,Impressions\n2026-11-01,Brand,999,9999\n")
    assert (await query(c, h, {"kind": "number"}, d_to="2026-11-01"))["value"] == 999
    # ...and a later keyword report doesn't overwrite it, but still replaces its own level.
    fewer = KEYWORDS.replace("02/11/2026,Brand,Sale,zest sale,Broad,40,700,12,1,90,5\n", "")
    done = await load(c, h, fewer)
    assert done["campaign_days_kept"] == 1
    assert (await query(c, h, {"kind": "number"}, d_to="2026-11-01"))["value"] == 999
    assert (await query(c, h, {"kind": "number"}, d_from="2026-11-02"))["value"] == 120  # from the new keyword file
    sale = await query(c, h, {"kind": "bar", "group": "keyword"}, d_from="2026-11-02")
    assert [b["name"] for b in sale["bars"]] == ["zest shoes"]  # the keyword that's gone from the report is gone

    # Deleting a day's results takes its finer rows with it.
    camp = (await c.get("/chat/data/campaigns", headers=h)).json()["campaigns"][0]["campaign_id"]
    assert (await c.delete(f"/chat/data/campaigns/{camp}/daily/2026-11-01", headers=h)).status_code == 200
    gone = await query(c, h, {"kind": "bar", "group": "keyword"}, d_to="2026-11-01")
    assert gone["bars"] == [] and "No results" in gone["note"]
    assert (await c.delete(f"/chat/data/campaigns/{camp}", headers=h)).status_code == 200
    left = await query(c, h, {"kind": "bar", "group": "keyword"}, status=422)  # no keyword rows left at all
    assert "none yet" in left["detail"]


async def test_a_breakdown_can_be_switched_on_or_off_in_the_preview(make_app):
    c, _ = await make_app()
    h = who(uuid.uuid4())
    csv = "Date,Campaign,Spend,Impressions,Theme\n2026-11-01,A,100,1000,Diwali\n2026-11-02,A,80,800,Winter\n"
    r = await c.post("/chat/data/imports?filename=x.csv", content=csv.encode(), headers=h)
    imp = r.json()
    assert imp["breakdowns"] == [] and imp["level"] == "Campaign"  # one theme a day: not a breakdown
    r = await c.put(f"/chat/data/imports/{imp['import_id']}/mapping", json={"breakdown_columns": ["Theme"]}, headers=h)
    assert r.status_code == 200 and r.json()["level"] == "Theme"
    r = await c.post(
        f"/chat/data/imports/{imp['import_id']}/commit", json={"client_name": "Acme", "platform": "meta"}, headers=h
    )
    assert r.status_code == 200, r.text
    themes = await query(c, h, {"kind": "bar", "group": "theme"})
    assert [(b["name"], b["value"]) for b in themes["bars"]] == [("Diwali", 100), ("Winter", 80)]
    r = await c.put(
        f"/chat/data/imports/{imp['import_id']}/mapping", json={"not_breakdown_columns": ["Theme"]}, headers=h
    )
    assert r.status_code == 422  # already imported


async def test_chat_uses_breakdowns(make_app):
    dates = {"date_from": "2026-11-01", "date_to": "2026-11-02"}
    turns = [
        FakeTurn(tool_calls=[("find_fields", {"query": "keyword"})]),
        FakeTurn(
            tool_calls=[
                (
                    "get_metrics",
                    {
                        "fields": ["spend", "conversions"],
                        "breakdown": "keyword",
                        "filters": {"match_type": "Exact"},
                        **dates,
                    },
                ),  # fmt: skip
                ("show_chart", {"kind": "bar", "metric": "spend", "group": "device", **dates}),
            ]
        ),
        FakeTurn("Exact match on zest shoes spent 220 for 11 conversions; most spend was on mobile."),
    ]
    c, model = await make_app(turns)
    org = uuid.uuid4()
    h = who(org, "org_admin,planner")
    await c.put(
        f"/chat/admin/orgs/{org}/settings", json={"chat_enabled": True}, headers=who(uuid.uuid4(), "agencyos_staff")
    )
    await load(c, h, KEYWORDS)
    await load(c, h, DEVICES)
    conv = (await c.post("/chat/conversations", headers=h)).json()["id"]
    r = await c.post(f"/chat/conversations/{conv}/messages", json={"text": "keywords and devices?"}, headers=h)
    events = [b for b in r.text.split("\n\n") if b.strip()]
    assert any(e.startswith("event: chart") for e in events)
    assert '"quality_flags": {}' in next(e for e in events if e.startswith("event: message.end"))

    found, metrics, _chart = [
        json.loads(m["content"]) for m in model.requests[-1]["messages"] if m.get("role") == "tool"
    ]
    keyword = next(b for b in found["breakdowns"] if b["key"] == "keyword")
    assert keyword["top_values"] == ["zest shoes", "zest sale"]
    assert {b["key"] for b in found["breakdowns"]} == {"ad_group", "keyword", "match_type", "device"}
    assert metrics["rows"] == [{"keyword": "zest shoes", "spend": 220, "conversions": 11}]
    assert metrics["level"] == "Ad group × Keyword × Match type" and metrics["scope"] == "Match type: Exact"
