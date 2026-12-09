"""Meta Marketing API (v27, Ads Insights): campaign, ad set, ad and breakdown figures by day.

Sign-in is Facebook Login with ``ads_read``; the short-lived token is swapped for a long-lived one (about 60 days),
after which the connection asks to be connected again. Insights come one row per day (``time_increment=1``), money in
the account currency's major units. ``actions`` and ``action_values`` are lists keyed by action type whose types
overlap, so each concept takes one chosen type (purchases: ``omni_purchase`` unless the connection says otherwise).
Breakdowns only come in Meta's allowed combinations, so each is its own level.
Field names: docs/research/platform-apis-2026-12/meta_tiktok.md.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

from chat_service.connectors.base import Account, AuthExpired, Connector, ConnectorError, Level, summed_actions

VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{VERSION}"
DIALOG = f"https://www.facebook.com/{VERSION}/dialog/oauth"

FIELDS = [
    "campaign_id",
    "campaign_name",
    "spend",
    "impressions",
    "clicks",
    "inline_link_clicks",
    "reach",
    "frequency",
    "actions",
    "action_values",
    "video_thruplay_watched_actions",
    "video_p25_watched_actions",
    "video_p50_watched_actions",
    "video_p75_watched_actions",
    "video_p100_watched_actions",
]
# Meta level and breakdowns per level; the columns name the breakdowns as Meta's export does.
LEVELS = {
    "campaign": ("campaign", [], {}),
    "ad_set": ("adset", [], {"adset_name": "Ad set name"}),
    "ad": ("ad", [], {"adset_name": "Ad set name", "ad_name": "Ad name"}),
    "age_gender": ("campaign", ["age", "gender"], {"age": "Age", "gender": "Gender"}),
    "placement": (
        "campaign",
        ["publisher_platform", "platform_position", "impression_device"],
        {
            "publisher_platform": "Publisher platform",
            "platform_position": "Placement",
            "impression_device": "Impression device",
        },
    ),
    "country": ("campaign", ["country"], {"country": "Country"}),
}
# action type → export column (one chosen type per concept; see the module note)
ACTION_COLUMNS = {
    "lead": "Leads",
    "landing_page_view": "Landing page views",
    "omni_add_to_cart": "Adds to cart",
    "omni_initiated_checkout": "Checkouts initiated",
    "omni_app_install": "App installs",
    "post_engagement": "Post engagements",
    "video_view": "3-second video plays",
}
VIDEO_COLUMNS = {
    "video_thruplay_watched_actions": "ThruPlays",
    "video_p25_watched_actions": "Video played to 25%",
    "video_p50_watched_actions": "Video played to 50%",
    "video_p75_watched_actions": "Video played to 75%",
    "video_p100_watched_actions": "Video played to 100%",
}


def num(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


class Meta(Connector):
    platform = "meta"
    label = "Meta (Facebook and Instagram)"
    levels = [
        Level("campaign", "Campaigns", [], default=True),
        Level("ad_set", "Ad sets", ["Ad set name"], default=True),
        Level("ad", "Ads", ["Ad set name", "Ad name"]),
        Level("age_gender", "Age and gender", ["Age", "Gender"], default=True),
        Level(
            "placement",
            "Placements and devices",
            ["Publisher platform", "Placement", "Impression device"],
            default=True,
        ),
        Level("country", "Countries", ["Country"]),
    ]
    repull_days = 28  # Meta's figures settle after 28 days
    chunk_days = 30
    max_history_days = 37 * 30
    note = "Needs a Meta app with Advanced Access to ads_read (Business Verification first)."

    def __init__(self, app_id: str, app_secret: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.app_id, self.app_secret = app_id, app_secret

    @property
    def configured(self) -> bool:
        return bool(self.app_id and self.app_secret)

    def authorize_url(self, state: str, redirect_uri: str, challenge: str | None) -> str:
        q = {
            "client_id": self.app_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": "ads_read",
            "response_type": "code",
        }
        return f"{DIALOG}?{urlencode(q)}"

    def _check(self, resp) -> dict[str, Any]:
        body = resp.json() if resp.content else {}
        if resp.status_code == 200:
            return body
        err = body.get("error", {}) if isinstance(body, dict) else {}
        if resp.status_code == 401 or err.get("code") == 190:  # 190: the access token has expired or was revoked
            raise AuthExpired("Meta no longer accepts this connection: connect it again.")
        raise ConnectorError(f"Meta API error ({resp.status_code}): {err.get('message') or resp.text[:300]}")

    async def exchange(self, code: str, redirect_uri: str, verifier: str | None) -> tuple[dict[str, Any], str]:
        short = self._check(
            await self.request(
                "GET",
                f"{GRAPH}/oauth/access_token",
                params={
                    "client_id": self.app_id,
                    "client_secret": self.app_secret,
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            )
        )
        long = self._check(
            await self.request(
                "GET",
                f"{GRAPH}/oauth/access_token",
                params={
                    "grant_type": "fb_exchange_token",
                    "client_id": self.app_id,
                    "client_secret": self.app_secret,
                    "fb_exchange_token": short["access_token"],
                },
            )
        )
        me = self._check(
            await self.request("GET", f"{GRAPH}/me", params={"fields": "name", "access_token": long["access_token"]})
        )
        return {"access_token": long["access_token"], "expires_in": long.get("expires_in")}, me.get("name") or "Meta"

    async def _pages(self, url: str, params: dict[str, Any] | None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        next_url: str | None = url
        while next_url:
            body = self._check(await self.request("GET", next_url, params=params))
            out.extend(body.get("data", []))
            next_url = (body.get("paging") or {}).get("next")
            params = None  # the next link carries every parameter
        return out

    async def accounts(self, creds: dict[str, Any]) -> list[Account]:
        rows = await self._pages(
            f"{GRAPH}/me/adaccounts",
            {
                "fields": "account_id,name,currency,timezone_name",
                "limit": 100,
                "access_token": creds.get("access_token", ""),
            },
        )
        return [
            Account(
                id=r["account_id"],
                name=r.get("name") or r["account_id"],
                currency=r.get("currency"),
                timezone=r.get("timezone_name"),
            )
            for r in rows
        ]

    async def fetch(self, creds, account, level, d_from, d_to, settings) -> list[dict[str, Any]]:
        meta_level, breakdowns, dims = LEVELS[level]
        conv = settings.get("conversion_action") or "omni_purchase"
        params: dict[str, Any] = {
            "level": meta_level,
            "fields": ",".join([*FIELDS, *(k for k in dims if k in ("adset_name", "ad_name"))]),
            "time_range": json.dumps({"since": d_from.isoformat(), "until": d_to.isoformat()}),
            "time_increment": 1,
            "limit": 500,
            "access_token": creds.get("access_token", ""),
        }
        if breakdowns:
            params["breakdowns"] = ",".join(breakdowns)
        rows = []
        for r in await self._pages(f"{GRAPH}/act_{account.id}/insights", params):
            row: dict[str, Any] = {
                "Day": r.get("date_start"),
                "Campaign ID": f"meta-{account.id}-{r.get('campaign_id')}",
                "Campaign": r.get("campaign_name"),
                "Platform": "Meta",
                "Cost": num(r.get("spend")) or 0,
                "Impressions": int(num(r.get("impressions")) or 0),
                "Clicks": int(num(r.get("inline_link_clicks")) or 0),  # link clicks: comparable with search clicks
                "Conversions": summed_actions(r.get("actions"), conv) or 0,
                "Conversion value": summed_actions(r.get("action_values"), conv) or 0,
                "Clicks (all)": int(num(r.get("clicks")) or 0),
                "Reach": int(num(r.get("reach")) or 0) if r.get("reach") is not None else None,
                "Frequency": num(r.get("frequency")),
            }
            for field, col in dims.items():
                row[col] = r.get(field)
            for action, col in ACTION_COLUMNS.items():
                row[col] = summed_actions(r.get("actions"), action)
            for field, col in VIDEO_COLUMNS.items():
                row[col] = summed_actions(r.get(field), "video_view")
            rows.append(row)
        return rows
