"""Google Ads API (v26, REST): campaign, ad group, keyword and device figures by day.

Sign-in is Google OAuth with the ``adwords`` scope (offline access, PKCE). Reports use GAQL through
``googleAds:searchStream``. Money arrives in micros (millionths) and is divided by 1,000,000; impression share arrives
as a fraction and is turned into a percentage. Dates are in each account's own time zone.
Field names: docs/research/platform-apis-2026-12/google.md (checked against the v26 reference).
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlencode

from chat_service.connectors.base import Account, AuthExpired, Connector, ConnectorError, Level

API = "https://googleads.googleapis.com/v26"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/adwords"

CORE = [
    "metrics.cost_micros",
    "metrics.impressions",
    "metrics.clicks",
    "metrics.conversions",
    "metrics.conversions_value",
]
CAMPAIGN_EXTRA = [
    "metrics.all_conversions",
    "metrics.all_conversions_value",
    "metrics.view_through_conversions",
    "metrics.interactions",
    "metrics.engagements",
    "metrics.video_trueview_views",
    "metrics.search_impression_share",
    "metrics.search_budget_lost_impression_share",
    "metrics.search_rank_lost_impression_share",
    "metrics.search_top_impression_share",
    "metrics.search_absolute_top_impression_share",
]
# GAQL field → export column. Percent fields (fractions in the API) are marked to be ×100.
COLUMNS = {
    "metrics.all_conversions": "All conv.",
    "metrics.all_conversions_value": "All conv. value",
    "metrics.view_through_conversions": "View-through conv.",
    "metrics.interactions": "Interactions",
    "metrics.engagements": "Engagements",
    "metrics.video_trueview_views": "Video views",
    "metrics.search_impression_share": "Search impr. share",
    "metrics.search_budget_lost_impression_share": "Search lost IS (budget)",
    "metrics.search_rank_lost_impression_share": "Search lost IS (rank)",
    "metrics.search_top_impression_share": "Search top IS",
    "metrics.search_absolute_top_impression_share": "Search abs. top IS",
    "metrics.historical_quality_score": "Quality score",
    "campaign.advertising_channel_type": "Campaign type",
    "campaign.status": "Campaign status",
}
PERCENT = {f for f in COLUMNS if "impression_share" in f}

QUERIES = {
    "campaign": (
        "campaign",
        ["campaign.advertising_channel_type", "campaign.status", *CORE, *CAMPAIGN_EXTRA],
        {},
    ),
    "ad_group": ("ad_group", ["ad_group.name", *CORE], {"ad_group.name": "Ad group"}),
    "keyword": (
        "keyword_view",
        [
            "ad_group.name",
            "ad_group_criterion.keyword.text",
            "ad_group_criterion.keyword.match_type",
            *CORE,
            "metrics.historical_quality_score",
        ],
        {
            "ad_group.name": "Ad group",
            "ad_group_criterion.keyword.text": "Keyword",
            "ad_group_criterion.keyword.match_type": "Match type",
        },
    ),
    "device": ("campaign", ["segments.device", *CORE], {"segments.device": "Device"}),
}


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(p.capitalize() for p in rest)


def pick(row: dict[str, Any], path: str) -> Any:
    """A GAQL field from a REST result row, whose keys are lowerCamelCase ("metrics.cost_micros" → costMicros)."""
    cur: Any = row
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(camel(part), cur.get(part))
    return cur


def num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class GoogleAds(Connector):
    platform = "google_ads"
    label = "Google Ads"
    levels = [
        Level("campaign", "Campaigns", [], default=True),
        Level("ad_group", "Ad groups", ["Ad group"], default=True),
        Level("keyword", "Keywords and match types", ["Ad group", "Keyword", "Match type"], default=True),
        Level("device", "Devices", ["Device"], default=True),
    ]
    repull_days = 30  # conversions keep arriving for weeks after the click; impression share is ~3 days late
    chunk_days = 31
    max_history_days = 37 * 30  # daily data goes back 37 months
    uses_pkce = True
    note = "Needs a Google Cloud project with Google Ads API access."

    def __init__(self, client_id: str, client_secret: str, login_customer_id: str = "", **kw: Any) -> None:
        super().__init__(**kw)
        self.client_id, self.client_secret = client_id, client_secret
        self.login_customer_id = login_customer_id.replace("-", "")

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def authorize_url(self, state: str, redirect_uri: str, challenge: str | None) -> str:
        q = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": f"{SCOPE} openid email",
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTH_URL}?{urlencode(q)}"

    async def exchange(self, code: str, redirect_uri: str, verifier: str | None) -> tuple[dict[str, Any], str]:
        resp = await self.request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "code_verifier": verifier or "",
            },
        )
        body = resp.json() if resp.content else {}
        if resp.status_code != 200 or not body.get("refresh_token"):
            raise ConnectorError(
                "Google didn't complete the sign-in: "
                f"{body.get('error_description') or body.get('error') or resp.status_code}"
            )
        name = "Google Ads"
        id_token = body.get("id_token")
        if id_token:  # only to show who connected it; the token came straight from Google over TLS
            import jwt

            email = jwt.decode(id_token, options={"verify_signature": False}).get("email")
            name = email or name
        return {"refresh_token": body["refresh_token"]}, name

    async def _token(self, creds: dict[str, Any]) -> str:
        resp = await self.request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": creds.get("refresh_token", ""),
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )
        body = resp.json() if resp.content else {}
        if resp.status_code == 400 and body.get("error") == "invalid_grant":
            raise AuthExpired("Google no longer accepts this connection: connect it again.")
        if resp.status_code != 200 or "access_token" not in body:
            raise ConnectorError(f"Google sign-in failed ({resp.status_code}).")
        return body["access_token"]

    def _headers(self, token: str) -> dict[str, str]:
        h = {"Authorization": f"Bearer {token}"}
        if self.login_customer_id:
            h["login-customer-id"] = self.login_customer_id
        return h

    def _check(self, resp) -> Any:
        if resp.status_code == 401:
            raise AuthExpired("Google no longer accepts this connection: connect it again.")
        if resp.status_code != 200:
            try:
                err = resp.json()
                err = err[0] if isinstance(err, list) else err
                msg = err.get("error", {}).get("message") or resp.text[:300]
            except ValueError:
                msg = resp.text[:300]
            raise ConnectorError(f"Google Ads API error ({resp.status_code}): {msg}")
        return resp.json()

    async def accounts(self, creds: dict[str, Any]) -> list[Account]:
        token = await self._token(creds)
        body = self._check(
            await self.request("GET", f"{API}/customers:listAccessibleCustomers", headers=self._headers(token))
        )
        out = []
        for name in body.get("resourceNames", []):
            cid = name.split("/")[-1]
            q = (
                "SELECT customer.id, customer.descriptive_name, customer.currency_code, customer.time_zone, "
                "customer.manager FROM customer"
            )
            res = self._check(
                await self.request(
                    "POST", f"{API}/customers/{cid}/googleAds:search", headers=self._headers(token), json={"query": q}
                )
            )
            for r in res.get("results", []):
                if pick(r, "customer.manager"):
                    continue  # manager accounts hold no figures of their own
                out.append(
                    Account(
                        id=cid,
                        name=pick(r, "customer.descriptive_name") or cid,
                        currency=pick(r, "customer.currency_code"),
                        timezone=pick(r, "customer.time_zone"),
                    )
                )
        return out

    def query(self, level: str, d_from: date, d_to: date) -> str:
        resource, fields, _ = QUERIES[level]
        select = ["segments.date", "campaign.id", "campaign.name", *fields]
        where = f"segments.date BETWEEN '{d_from.isoformat()}' AND '{d_to.isoformat()}'"
        if level != "campaign":
            where += " AND metrics.impressions > 0"
        return f"SELECT {', '.join(dict.fromkeys(select))} FROM {resource} WHERE {where}"

    async def fetch(self, creds, account, level, d_from, d_to, settings) -> list[dict[str, Any]]:
        token = await self._token(creds)
        body = self._check(
            await self.request(
                "POST",
                f"{API}/customers/{account.id}/googleAds:searchStream",
                headers=self._headers(token),
                json={"query": self.query(level, d_from, d_to)},
            )
        )
        _, fields, dims = QUERIES[level]
        rows = []
        for batch in body if isinstance(body, list) else [body]:
            for r in batch.get("results", []):
                cost = num(pick(r, "metrics.cost_micros"))
                row: dict[str, Any] = {
                    "Day": pick(r, "segments.date"),
                    "Campaign ID": f"gads-{account.id}-{pick(r, 'campaign.id')}",
                    "Campaign": pick(r, "campaign.name"),
                    "Platform": "Google Ads",
                    "Cost": round(cost / 1_000_000, 2) if cost is not None else 0,
                    "Impressions": int(num(pick(r, "metrics.impressions")) or 0),
                    "Clicks": int(num(pick(r, "metrics.clicks")) or 0),
                    "Conversions": num(pick(r, "metrics.conversions")) or 0,
                    "Conversion value": num(pick(r, "metrics.conversions_value")) or 0,
                }
                for f, col in dims.items():
                    row[col] = pick(r, f)
                for f in fields:
                    if f in COLUMNS:
                        v = pick(r, f)
                        if f in PERCENT:
                            v = num(v)
                            v = round(v * 100, 2) if v is not None else None
                        row[COLUMNS[f]] = v
                rows.append(row)
        return rows
