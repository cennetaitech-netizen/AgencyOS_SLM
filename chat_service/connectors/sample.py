"""A pretend ad platform for trying connections locally (CHAT_SAMPLE_CONNECTOR=true; never in production).

It signs in without leaving the site, offers two made-up ad accounts, and returns the same figures for the same
campaign and day every time, at campaign, keyword and device level, so syncs, re-pulls and breakdowns can be
checked end to end. The keyword and device splits add up exactly to the campaign's day.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

from chat_service.connectors.base import Account, Connector, Level

ACCOUNTS = [
    Account("sample-101", "Sample Brand Co (search)", "INR", "Asia/Kolkata"),
    Account("sample-202", "Sample Retail (search)", "INR", "Asia/Kolkata"),
]
CAMPAIGNS = {
    "sample-101": [("c1", "Brand - Exact"), ("c2", "Generic - Shoes"), ("c3", "Competitor")],
    "sample-202": [("c4", "Festive Sale"), ("c5", "Always On")],
}
KEYWORDS = {
    "c1": [("Brand", "sample brand", "Exact"), ("Brand", "sample brand shoes", "Phrase")],
    "c2": [
        ("Shoes", "running shoes", "Broad"),
        ("Shoes", "buy shoes online", "Phrase"),
        ("Sale", "shoes sale", "Exact"),
    ],
    "c3": [("Rivals", "rival brand shoes", "Broad")],
    "c4": [("Festive", "festive offers", "Broad"), ("Festive", "diwali sale", "Phrase")],
    "c5": [("Always", "online shopping", "Broad")],
}
DEVICES = [("Mobile phones", 0.62), ("Computers", 0.3), ("Tablets", 0.08)]


def _day(campaign: str, day: date) -> dict[str, float]:
    rnd = random.Random(int(hashlib.sha256(f"{campaign}:{day.isoformat()}".encode()).hexdigest()[:12], 16))
    impressions = rnd.randint(4000, 30000)
    clicks = int(impressions * rnd.uniform(0.02, 0.07))
    cost = round(clicks * rnd.uniform(8, 25), 2)
    conversions = int(clicks * rnd.uniform(0.02, 0.09))
    value = round(conversions * rnd.uniform(600, 1800), 2)
    return {"impressions": impressions, "clicks": clicks, "cost": cost, "conversions": conversions, "value": value}


def _split(total: float, shares: list[float], whole: bool) -> list[float]:
    """Shares of a total that add up to it exactly (to the cent, or to the unit for counts)."""
    raw = [total * s / sum(shares) for s in shares]
    parts = [int(x) for x in raw] if whole else [round(x, 2) for x in raw]
    parts[0] = (total - sum(parts[1:])) if whole else round(total - sum(parts[1:]), 2)
    return parts


class Sample(Connector):
    platform = "sample"
    label = "Sample platform (made-up figures)"
    levels = [
        Level("campaign", "Campaigns", [], default=True),
        Level("keyword", "Keywords and match types", ["Ad group", "Keyword", "Match type"], default=True),
        Level("device", "Devices", ["Device"], default=True),
    ]
    repull_days = 3
    chunk_days = 31
    max_history_days = 400
    note = "For trying connections on a test site. Not available in production."

    def authorize_url(self, state: str, redirect_uri: str, challenge: str | None) -> str:
        # Signs in on this site itself: the next page sends the browser straight back with a code.
        base = redirect_uri.rsplit("/", 1)[0]
        return f"{base}/sample/authorize?{urlencode({'state': state, 'redirect_uri': redirect_uri})}"

    async def exchange(self, code: str, redirect_uri: str, verifier: str | None) -> tuple[dict[str, Any], str]:
        return {"sample": True}, "Sample account"

    async def accounts(self, creds: dict[str, Any]) -> list[Account]:
        return list(ACCOUNTS)

    async def fetch(self, creds, account, level, d_from, d_to, settings) -> list[dict[str, Any]]:
        rows = []
        day = d_from
        while day <= d_to:
            for cid, name in CAMPAIGNS.get(account.id, []):
                t = _day(cid, day)
                base = {
                    "Day": day.isoformat(),
                    "Campaign ID": f"sample-{cid}",
                    "Campaign": name,
                    "Platform": "Google Ads",
                }
                if level == "campaign":
                    rows.append(
                        {
                            **base,
                            "Cost": t["cost"],
                            "Impressions": t["impressions"],
                            "Clicks": t["clicks"],
                            "Conversions": t["conversions"],
                            "Conversion value": t["value"],
                            "Search impr. share": round(40 + (t["clicks"] % 45), 2),
                        }
                    )
                    continue
                if level == "keyword":
                    parts = KEYWORDS[cid]
                    shares = [1.0 + i * 0.6 for i in range(len(parts))]
                    dims = [{"Ad group": g, "Keyword": k, "Match type": m} for g, k, m in parts]
                else:
                    shares = [s for _, s in DEVICES]
                    dims = [{"Device": d} for d, _ in DEVICES]
                splits = {
                    "Cost": _split(t["cost"], shares, False),
                    "Impressions": _split(t["impressions"], shares, True),
                    "Clicks": _split(t["clicks"], shares, True),
                    "Conversions": _split(t["conversions"], shares, True),
                    "Conversion value": _split(t["value"], shares, False),
                }
                for i, d in enumerate(dims):
                    rows.append({**base, **d, **{col: vals[i] for col, vals in splits.items()}})
            day += timedelta(days=1)
        return rows
