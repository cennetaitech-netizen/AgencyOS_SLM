"""What every ad platform connector provides, and the parts they share.

A connector signs a person in to the platform (OAuth), lists the ad accounts they can see, and pulls one level of
figures (campaign, ad group, keyword, device, …) for a date range. It returns rows named the way the platform's own
export names its columns ("Day", "Campaign", "Cost", "Search impr. share", "Ad set name", …), so the importer's
matching, field types, breakdown levels and campaign-total rules apply to platform data exactly as to an uploaded file.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import httpx

from chat_service.data.importer import Table

# The columns every row carries, whatever the level.
BASE_COLUMNS = ["Day", "Client", "Campaign ID", "Campaign", "Platform"]
CORE_COLUMNS = ["Cost", "Impressions", "Clicks", "Conversions", "Conversion value"]


class ConnectorError(Exception):
    """The platform refused or failed; the message is safe to show to the agency."""


class AuthExpired(ConnectorError):
    """The platform no longer accepts the saved sign-in: someone has to connect again."""


@dataclass
class Account:
    id: str
    name: str
    currency: str | None = None
    timezone: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "currency": self.currency, "timezone": self.timezone}


@dataclass
class Level:
    key: str
    label: str
    columns: list[str] = field(default_factory=list)  # the breakdown columns this level adds
    default: bool = False  # pulled unless the connection turns it off


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def date_chunks(d_from: date, d_to: date, days: int) -> list[tuple[date, date]]:
    out, cur = [], d_from
    while cur <= d_to:
        end = min(d_to, cur + timedelta(days=days - 1))
        out.append((cur, end))
        cur = end + timedelta(days=1)
    return out


class Connector:
    platform = ""
    label = ""
    levels: list[Level] = []
    repull_days = 7  # the platform revises recent days; each pull fetches these again
    chunk_days = 31  # the most days one request asks for
    max_history_days = 365 * 3
    uses_pkce = False
    note = ""  # shown beside the platform in the Connections list

    def __init__(self, http: httpx.AsyncClient | None = None, backoff_seconds: float = 2.0) -> None:
        self.http = http or httpx.AsyncClient(timeout=60.0)
        self.backoff = backoff_seconds

    @property
    def configured(self) -> bool:
        return True

    # ---- to implement
    def authorize_url(self, state: str, redirect_uri: str, challenge: str | None) -> str:
        raise NotImplementedError

    async def exchange(self, code: str, redirect_uri: str, verifier: str | None) -> tuple[dict[str, Any], str]:
        """The saved credentials and a name for the connection (who connected it)."""
        raise NotImplementedError

    async def accounts(self, creds: dict[str, Any]) -> list[Account]:
        raise NotImplementedError

    async def fetch(
        self, creds: dict[str, Any], account: Account, level: str, d_from: date, d_to: date, settings: dict[str, Any]
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    # ---- shared
    async def request(self, method: str, url: str, **kw: Any) -> httpx.Response:
        """One API call, retried with a growing wait when the platform says to slow down or has a passing fault."""
        for attempt in range(4):
            resp = await self.http.request(method, url, **kw)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                try:
                    wait = float(resp.headers.get("Retry-After", "0"))
                except ValueError:
                    wait = 0.0
                await asyncio.sleep(min(60.0, wait or self.backoff * (2**attempt)))
                continue
            return resp
        return resp  # pragma: no cover - the loop always returns

    def level(self, key: str) -> Level:
        for lv in self.levels:
            if lv.key == key:
                return lv
        raise ConnectorError(f"{self.label} has no level {key!r}")

    def table(self, rows: list[dict[str, Any]], level: str) -> Table:
        """Rows as an export-like table: the base and core columns, the level's breakdowns, then every other column
        any row had, in first-seen order."""
        header = [*BASE_COLUMNS, *self.level(level).columns, *CORE_COLUMNS]
        for r in rows:
            for k in r:
                if k not in header:
                    header.append(k)
        return Table(header, [[r.get(h) for h in header] for r in rows], sheet=None, header_row=1)


def summed_actions(actions: list[dict[str, Any]] | None, action_type: str) -> float | None:
    """Meta-style lists of {action_type, value}: the value for one type (never the whole list added up, because
    the types overlap)."""
    for a in actions or []:
        if a.get("action_type") == action_type:
            try:
                return float(a.get("value") or 0)
            except (TypeError, ValueError):
                return None
    return None
