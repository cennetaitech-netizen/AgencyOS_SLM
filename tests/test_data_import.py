"""The file importer on its own: reading exports, matching columns, checking values (no database)."""

from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal

import pytest
from openpyxl import Workbook

from chat_service.data.importer import (
    ImportFileError,
    Table,
    check,
    guess_mapping,
    parse_date,
    parse_number,
    parse_platform,
    read_table,
    slug_id,
)

# A Google Ads style export: a title line and a date-range line before the header, Indian digit grouping,
# a currency suffix on the cost column, abbreviated headers, and a total row at the end.
GOOGLE_CSV = """Campaign performance report
"1 November 2026 - 2 November 2026"
Day,Campaign,Account,Cost (INR),Impr.,Clicks,Conversions,Conv. value
01/11/2026,Acme Diwali Search,Acme Foods,"1,23,456.50","48,210",1032,61,"58,210.00"
02/11/2026,Acme Diwali Search,Acme Foods,"12,000",40000,900,40,30000
01/11/2026,Acme Brand,Acme Foods,500,2000,30,1,800
Total: Account,,,"1,35,956.50",90210,1962,102,89010
"""


def xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_google_ads_csv_with_title_lines_and_total_row():
    table = read_table(GOOGLE_CSV.encode(), "report.csv")
    assert table.header_row == 3
    m = guess_mapping(table.header)
    assert {k: table.header[v] for k, v in m.items() if v is not None} == {
        "date": "Day",
        "campaign": "Campaign",
        "client": "Account",
        "spend": "Cost (INR)",
        "impressions": "Impr.",
        "clicks": "Clicks",
        "conversions": "Conversions",
        "revenue": "Conv. value",
    }
    result = check(table)
    assert result.errors == []
    assert result.rows_skipped == 1  # the total row
    assert result.missing == ["platform"]  # no platform column: the import asks for it
    first = result.rows[0]
    assert (first.day, first.client_name, first.campaign_name) == (date(2026, 11, 1), "Acme Foods", "Acme Brand")
    report = result.report()
    assert report["rows_ok"] == 3
    assert report["totals"]["spend"] == pytest.approx(135956.5)
    assert report["totals"]["impressions"] == 90210
    assert (report["date_from"], report["date_to"]) == ("2026-11-01", "2026-11-02")
    assert [c["campaign"] for c in report["campaigns"]] == ["Acme Diwali Search", "Acme Brand"]  # biggest first


def test_meta_xlsx_picks_the_sheet_with_data_and_reads_date_cells():
    data = xlsx(
        {
            "Notes": [["Exported from Meta Ads Manager"], ["Contact: someone"]],
            "Raw Data": [
                [
                    "Reporting starts",
                    "Campaign name",
                    "Platform",
                    "Amount spent (INR)",
                    "Impressions",
                    "Link clicks",
                    "Results",
                    "Purchases conversion value",
                ],
                [datetime(2026, 11, 3), "Nova Leads", "Facebook", 2500.75, 10000, 150, 12, 9000],
                [datetime(2026, 11, 3), "Nova Leads", "Instagram", 1000, 5000, 60, 3, 2000],
            ],
        }
    )
    table = read_table(data, "meta.xlsx")
    assert table.sheet == "Raw Data"
    result = check(table)
    assert result.errors == []
    # Both rows are Meta (Facebook and Instagram) on the same campaign and day: added together.
    assert len(result.rows) == 1
    r = result.rows[0]
    assert (r.platform, r.spend, r.impressions, r.clicks, r.combined) == ("meta", Decimal("3500.75"), 15000, 210, 2)
    assert any("added together" in w for w in result.warnings)
    assert result.missing == ["client"]


def test_bad_values_reject_the_row_and_point_at_the_file_line():
    csv = (
        "Date,Campaign,Spend,Impressions,Clicks\n"
        "2026-11-01,Good,100,1000,10\n"
        "2026-13-45,Bad date,100,1000,10\n"
        "2026-11-01,Bad spend,lots,1000,10\n"
        "2026-11-01,Negative,100,-5,10\n"
        "2026-11-01,Fraction clicks,100,1000,2.5\n"
        "2026-11-02,Good,200,2000,20\n"
    )
    result = check(read_table(csv.encode(), "x.csv"))
    assert [r.campaign_name for r in result.rows] == ["Good", "Good"]
    assert result.rows_rejected == 4
    by_line = {e.row: (e.column, e.problem) for e in result.errors}
    assert by_line[3][0] == "Date" and "not a date" in by_line[3][1]
    assert by_line[4] == ("Spend", "not a number: 'lots'")
    assert by_line[5] == ("Impressions", "negative")
    assert by_line[6] == ("Clicks", "should be a whole number")
    report = result.report()
    assert (report["rows_ok"], report["rows_rejected"], report["errors_total"]) == (2, 4, 4)


def test_error_lines_count_blank_lines_in_the_file():
    csv = "Date,Campaign,Spend\n\n2026-11-01,A,1\n\n\n2026-11-02,B,x\n"
    result = check(read_table(csv.encode(), "x.csv"))
    assert [e.row for e in result.errors] == [6]


def test_missing_required_column_blocks_until_mapped():
    csv = "Date,Campaign,Investment\n2026-11-01,A,100\n"
    table = read_table(csv.encode(), "x.csv")
    result = check(table)
    assert result.rows == []
    report = result.report()
    assert report["missing_required"] == ["spend"]
    assert "spend" in report["blocking"]
    # The user picks "Investment" as the spend column.
    remapped = check(table, {**guess_mapping(table.header), "spend": 2})
    assert remapped.extra == {}
    assert remapped.rows[0].spend == Decimal(100)


def test_unreadable_files():
    with pytest.raises(ImportFileError, match="empty"):
        read_table(b"", "a.csv")
    with pytest.raises(ImportFileError, match=".xls files"):
        read_table(b"x", "old.xls")
    with pytest.raises(ImportFileError, match=r"\.csv or \.xlsx"):
        read_table(b"x", "report.pdf")
    with pytest.raises(ImportFileError, match="header row"):
        read_table(b"foo,bar\n1,2\n", "a.csv")
    with pytest.raises(ImportFileError, match="Excel"):
        read_table(b"not a zip", "a.xlsx")


def test_semicolon_csv_and_unknown_platform_saved_as_other():
    csv = "Date;Campaign;Channel;Spend\n2026-11-01;A;Snapchat;10,5\n2026-11-01;B;Google;3\n"
    result = check(read_table(csv.encode("cp1252"), "eu.csv"))
    # "10,5" with semicolon CSVs is ambiguous (decimal comma or thousands): we read commas as thousands
    # separators, so it is 105. The preview shows the figure before anything is saved.
    assert [(r.campaign_name, r.platform, r.spend) for r in result.rows] == [
        ("A", "other", Decimal(105)),
        ("B", "google_ads", Decimal(3)),
    ]
    assert any("Snapchat" in w for w in result.warnings)


def test_value_parsers():
    assert parse_number("₹1,23,456.50") == Decimal("123456.50")
    assert parse_number("Rs. 500") == Decimal(500)
    assert parse_number("") == parse_number("-") == parse_number(None) == 0
    assert parse_number(12.5) == Decimal("12.5")
    with pytest.raises(ValueError):
        parse_number("(200)")  # accounting-style negative
    assert parse_date("2026-11-05T00:00:00") == date(2026, 11, 5)
    assert parse_date("5 Nov 2026") == parse_date("05/11/2026") == parse_date(46331) == date(2026, 11, 5)
    assert parse_platform("Facebook Ads - India") == "meta"
    assert parse_platform("AdWords") == "google_ads"
    assert parse_platform("Display & Video 360") is None or parse_platform("DV360") == "dv360"
    assert parse_platform("") is None


def test_slug_ids_are_stable_and_safe():
    assert slug_id("cmp", "Acme Foods", "Diwali Search") == slug_id("cmp", "acme  foods", "DIWALI search!")
    assert slug_id("cmp", "Acme", "A") != slug_id("cmp", "Acme", "B")
    assert len(slug_id("cl", "x" * 500)) <= 64


def test_table_round_trips_through_json():
    data = xlsx({"S": [["Date", "Campaign", "Spend"], [datetime(2026, 11, 1), "A", 1.5]]})
    table = read_table(data, "a.xlsx")
    again = Table.from_json(table.to_json())
    assert check(again).rows[0].day == date(2026, 11, 1)
