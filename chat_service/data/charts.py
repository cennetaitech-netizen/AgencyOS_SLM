"""Charts and dashboards over an organisation's stored campaign data.

One query engine serves the chat's ``show_chart`` tool and the Dashboards tab, so a chart in an answer and the same
tile on a dashboard always show the same figures. Ratios (CTR, CPC, CPM, CPA, ROAS) are worked out from the summed
spend, clicks, impressions, conversions and revenue of each bar or point, never averaged.

Four kinds of chart:
* ``number``: one figure for the date range, with the change against the same number of days just before it.
* ``line``: a measure over time (by day, week or month), optionally one line per platform.
* ``bar``: a measure by campaign, client or platform; the biggest ten, the rest added up as "Other".
* ``table``: every measure by campaign, client or platform (plus up to ten extra fields).

Besides the core measures, any field in the organisation's catalogue (``data_fields``: impression share, reach, video
views, …) can be charted. Each one adds up by its own rule: summed, a weighted or plain average, the latest value,
or — for reach and frequency — a value only where a single campaign-day is shown.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Date, Numeric, and_, case, cast, func, select
from sqlalchemy.dialects.postgresql import ARRAY, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.data.fields import KNOWN, FieldDef
from chat_service.data.importer import PLATFORM_LABELS, PLATFORMS, norm
from chat_service.data.store import DataError, NotFound, _floatify
from chat_service.db.schema import data_campaigns, data_clients, data_daily, data_dashboards, data_fields
from chat_service.tools.product import _derived
from chat_service.tools.registry import Tool, ToolContext, ToolInputError

KEY = r"^[a-z0-9_]{1,64}$"
Platform = Literal[tuple(PLATFORMS)]  # type: ignore[valid-type]

# metric → (label, unit, whether a rise is good: True, False, or None for neither)
METRICS: dict[str, tuple[str, str, bool | None]] = {
    "spend": ("Spend", "money", None),
    "impressions": ("Impressions", "count", True),
    "clicks": ("Clicks", "count", True),
    "conversions": ("Conversions", "count", True),
    "revenue": ("Revenue", "money", True),
    "ctr_pct": ("CTR", "percent", True),
    "cpc": ("CPC", "money", False),
    "cpm": ("CPM", "money", False),
    "cpa": ("CPA", "money", False),
    "roas": ("ROAS", "ratio", True),
}
SUMMED = ("impressions", "clicks", "spend", "conversions", "revenue")
PRESETS = {
    "last_7_days": "Last 7 days",
    "last_30_days": "Last 30 days",
    "last_90_days": "Last 90 days",
    "this_month": "This month",
    "last_month": "Last month",
    "all": "All dates",
    "custom": "Custom dates",
}
GROUP_LABELS = {"day": "day", "week": "week", "month": "month", "campaign": "campaign", "client": "client"}
MAX_POINTS = 92  # a daily line covers up to about three months; longer ranges switch to weeks, then months
MAX_BARS = 10
MAX_TABLE_ROWS = 50
MAX_DAYS = 731
MAX_DASHBOARDS = 20
MAX_TILES = 24


class ChartSpec(BaseModel):
    """What to chart. The date range is separate (a dashboard's range applies to all its tiles)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["number", "line", "bar", "table"]
    metric: str = Field(default="spend", pattern=KEY)  # a core measure (METRICS) or a field key from the catalogue
    group: Literal["auto", "day", "week", "month", "campaign", "client", "platform"] | None = None
    split_by: Literal["platform"] | None = None
    client_id: str | None = Field(default=None, max_length=64)
    campaign_id: str | None = Field(default=None, max_length=64)
    platform: Platform | None = None
    title: str | None = Field(default=None, max_length=120)
    fields: list[str] | None = Field(default=None, max_length=10)  # a table's extra columns

    @model_validator(mode="after")
    def _rules(self) -> ChartSpec:
        if self.fields:
            if self.kind != "table":
                raise ValueError("only a table can have extra columns")
            if any(not re.match(KEY, f) for f in self.fields):
                raise ValueError("fields must be field keys")
            self.fields = list(dict.fromkeys(f for f in self.fields if f not in METRICS)) or None
        else:
            self.fields = None
        if self.kind == "line":
            self.group = self.group or "auto"
            if self.group not in ("auto", "day", "week", "month"):
                raise ValueError("a line chart is grouped by day, week or month")
        elif self.kind in ("bar", "table"):
            self.group = self.group or "campaign"
            if self.group not in ("campaign", "client", "platform"):
                raise ValueError(f"a {self.kind} chart is grouped by campaign, client or platform")
        else:
            self.group = None
        if self.split_by and self.kind != "line":
            raise ValueError("only a line chart can be split by platform")
        if self.split_by and self.platform:
            raise ValueError("a chart filtered to one platform can't also be split by platform")
        if self.title is not None:
            self.title = self.title.strip() or None
        return self


class Tile(ChartSpec):
    id: str | None = Field(default=None, max_length=32)


class RangeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: Literal["last_7_days", "last_30_days", "last_90_days", "this_month", "last_month", "all", "custom"] = (
        "last_30_days"
    )
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def _custom(self) -> RangeSpec:
        if self.preset == "custom":
            if not (self.date_from and self.date_to):
                raise ValueError("custom dates need both date_from and date_to")
            if self.date_to < self.date_from:
                raise ValueError("date_to is before date_from")
            if (self.date_to - self.date_from).days > MAX_DAYS:
                raise ValueError("the date range is longer than two years; use a shorter range")
        else:
            self.date_from = self.date_to = None
        return self


class DashboardFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range: RangeSpec = Field(default_factory=RangeSpec)
    client_id: str | None = Field(default=None, max_length=64)


def first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    msg = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
    where = ".".join(str(x) for x in err.get("loc", ()) if x != "__root__")
    return f"{where}: {msg}" if where and err.get("type") != "value_error" else msg


def org_today(timezone: str) -> date:
    try:
        return datetime.now(ZoneInfo(timezone)).date()
    except Exception:  # noqa: BLE001 - unknown timezone name: fall back to UTC
        return datetime.now(UTC).date()


def _buckets(d_from: date, d_to: date, grain: str) -> list[date]:
    if grain == "day":
        return [d_from + timedelta(days=i) for i in range((d_to - d_from).days + 1)]
    if grain == "week":
        start = d_from - timedelta(days=d_from.weekday())  # weeks start on Monday (Postgres date_trunc)
        return [start + timedelta(days=7 * i) for i in range((d_to - start).days // 7 + 1)]
    out, cur = [], d_from.replace(day=1)
    while cur <= d_to:
        out.append(cur)
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _xnum(v: Any) -> int | float | None:
    if v is None:
        return None
    f = float(v)
    return int(f) if f == int(f) and abs(f) < 1e15 else round(f, 4)


def _metrics(row: Any, xs: list[FieldDef] = ()) -> dict[str, Any]:
    """Core measures and ratios from a row of sums, plus any extra fields (labelled ``x__<key>``)."""
    m = row._mapping if hasattr(row, "_mapping") else row
    out = _derived(_floatify(m))
    for fd in xs:
        out[fd.key] = _xnum(m.get(f"x__{fd.key}"))
    return out


def extra_expr(fd: FieldDef) -> Any:
    """SQL for one extra field over the rows of a group, by the field's rule. Only JSON numbers count, so a stray
    value can never break the query."""
    d = data_daily.c
    raw = d.extra[fd.key]
    is_num = func.jsonb_typeof(raw) == "number"
    v = case((is_num, cast(raw.astext, Numeric)))
    if fd.aggregation == "sum":
        e = func.sum(v)
    elif fd.aggregation == "weighted_avg":
        w = getattr(d, fd.weight or "impressions")
        e = func.sum(v * w) / func.nullif(func.sum(case((is_num, w))), 0)
    elif fd.aggregation == "avg":
        e = func.avg(v)
    elif fd.aggregation == "last":
        e = func.array_remove(func.array_agg(aggregate_order_by(v, d.day.desc())), None, type_=ARRAY(Numeric))[1]
    else:  # "none": reach and frequency only make sense for a single campaign-day
        e = case((func.count(v) == 1, func.max(v)))
    return e.label(f"x__{fd.key}")


def _empty_totals() -> dict[str, Any]:
    return dict.fromkeys(SUMMED, 0)


class Charts:
    def __init__(self, db: AsyncEngine) -> None:
        self.db = db

    # ------------------------------------------------------------------ the query engine

    async def run(
        self,
        org_id: uuid.UUID,
        spec: ChartSpec,
        rng: RangeSpec,
        *,
        currency: str,
        today: date,
        client_filter: str | None = None,
    ) -> dict[str, Any]:
        """Chart data for one spec. ``client_filter`` (a dashboard's client) applies when the chart has no client
        or campaign of its own."""
        if client_filter and not spec.client_id and not spec.campaign_id:
            spec = spec.model_copy(update={"client_id": client_filter})
        async with self.db.connect() as conn:
            d_from, d_to = await self._range(conn, org_id, rng, today)
            scope = await self._scope(conn, org_id, spec)
            as_of = await conn.scalar(select(func.max(data_daily.c.updated_at)).where(data_daily.c.org_id == org_id))
            defs = await self.resolve(conn, org_id, [spec.metric, *(spec.fields or [])])
            label, unit, up_is_good = _describe(spec.metric, defs)
            xs = list(defs.values())
            out: dict[str, Any] = {
                "kind": spec.kind,
                "metric": spec.metric,
                "metric_label": label,
                "unit": unit,
                "currency": currency,
                "date_from": d_from.isoformat(),
                "date_to": d_to.isoformat(),
                "range_label": None if rng.preset == "custom" else PRESETS[rng.preset],
                "scope": scope,
                "data_as_of": as_of.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
                if as_of
                else None,
                "spec": spec.model_dump(exclude_none=True, exclude={"id"} if isinstance(spec, Tile) else None),
            }
            if spec.metric in defs:
                out["how"] = defs[spec.metric].how()
            if spec.kind == "number":
                out.update(await self._number(conn, org_id, spec, d_from, d_to, rng.preset, xs))
                out["up_is_good"] = up_is_good
            elif spec.kind == "line":
                out.update(await self._line(conn, org_id, spec, d_from, d_to, xs))
            elif spec.kind == "bar":
                out.update(await self._bar(conn, org_id, spec, d_from, d_to, xs))
            else:
                out.update(await self._table(conn, org_id, spec, d_from, d_to, xs))
        out["title"] = spec.title or _title(spec, out.get("grain"), scope, label)
        if out.pop("_empty", False):
            out["note"] = "No results are stored for this date range."
        return out

    async def resolve(self, conn, org_id: uuid.UUID, keys: list[str]) -> dict[str, FieldDef]:
        """The catalogue entries for the extra fields among ``keys`` (core measures need none). Unknown, hidden or
        text fields are refused."""
        wanted = [k for k in dict.fromkeys(keys) if k not in METRICS]
        if not wanted:
            return {}
        rows = {
            r.field_key: r
            for r in await conn.execute(
                select(data_fields).where(and_(data_fields.c.org_id == org_id, data_fields.c.field_key.in_(wanted)))
            )
        }
        out: dict[str, FieldDef] = {}
        for k in wanted:
            r = rows.get(k)
            if r is None:
                raise NotFound(f"field {k!r} not found (use find_fields to look up field keys)")
            if r.hidden:
                raise DataError(f"the field {r.label!r} is hidden in the Fields list")
            if r.unit == "text":
                raise DataError(f"{r.label!r} is text, so it can't be charted or added up")
            out[k] = FieldDef(r.field_key, r.label, r.unit, r.aggregation, r.weight)
        return out

    async def _range(self, conn, org_id: uuid.UUID, rng: RangeSpec, today: date) -> tuple[date, date]:
        p = rng.preset
        if p == "custom":
            assert rng.date_from and rng.date_to
            return rng.date_from, rng.date_to
        if p.startswith("last_") and p.endswith("_days"):
            n = int(p.split("_")[1])
            end = today - timedelta(days=1)  # like the ad platforms: whole days, not today so far
            return end - timedelta(days=n - 1), end
        if p == "this_month":
            return today.replace(day=1), today
        if p == "last_month":
            end = today.replace(day=1) - timedelta(days=1)
            return end.replace(day=1), end
        lo, hi = (
            await conn.execute(
                select(func.min(data_daily.c.day), func.max(data_daily.c.day)).where(data_daily.c.org_id == org_id)
            )
        ).one()
        if lo is None:
            return today - timedelta(days=29), today
        if (hi - lo).days > MAX_DAYS:
            lo = hi - timedelta(days=MAX_DAYS)
        return lo, hi

    async def _scope(self, conn, org_id: uuid.UUID, spec: ChartSpec) -> str | None:
        """What the chart is limited to, in words (and a check that the client or campaign exists)."""
        parts = []
        if spec.campaign_id:
            name = await conn.scalar(
                select(data_campaigns.c.name).where(
                    and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == spec.campaign_id)
                )
            )
            if name is None:
                is_client = await conn.scalar(
                    select(data_clients.c.name).where(
                        and_(data_clients.c.org_id == org_id, data_clients.c.client_id == spec.campaign_id)
                    )
                )
                if is_client is not None:  # models sometimes pass the client's ID as the campaign
                    raise NotFound(f"{spec.campaign_id!r} is a client ID, not a campaign: pass it as client_id")
                raise NotFound(f"campaign {spec.campaign_id!r} not found")
            parts.append(name)
        elif spec.client_id:
            name = await conn.scalar(
                select(data_clients.c.name).where(
                    and_(data_clients.c.org_id == org_id, data_clients.c.client_id == spec.client_id)
                )
            )
            if name is None:
                raise NotFound(f"client {spec.client_id!r} not found")
            parts.append(name)
        if spec.platform:
            parts.append(PLATFORM_LABELS[spec.platform])
        return " · ".join(parts) or None

    @staticmethod
    def _from_where(org_id: uuid.UUID, spec: ChartSpec, d_from: date, d_to: date):
        c, d, cl = data_campaigns.c, data_daily.c, data_clients.c
        joined = data_daily.join(data_campaigns, and_(c.org_id == d.org_id, c.campaign_id == d.campaign_id)).outerjoin(
            data_clients, and_(cl.org_id == c.org_id, cl.client_id == c.client_id)
        )
        conds = [d.org_id == org_id, d.day >= d_from, d.day <= d_to]
        if spec.client_id:
            conds.append(c.client_id == spec.client_id)
        if spec.campaign_id:
            conds.append(c.campaign_id == spec.campaign_id)
        if spec.platform:
            conds.append(c.platform == spec.platform)
        return joined, and_(*conds)

    @staticmethod
    def _sums(xs: list[FieldDef] = ()) -> list[Any]:
        core = [func.coalesce(func.sum(getattr(data_daily.c, k)), 0).label(k) for k in SUMMED]
        return core + [extra_expr(fd) for fd in xs]

    async def _totals(self, conn, org_id, spec, d_from, d_to, xs: list[FieldDef] = ()) -> dict[str, Any]:
        joined, where = self._from_where(org_id, spec, d_from, d_to)
        return _metrics((await conn.execute(select(*self._sums(xs)).select_from(joined).where(where))).one(), xs)

    async def _number(self, conn, org_id, spec, d_from, d_to, preset, xs: list[FieldDef] = ()) -> dict[str, Any]:
        cur = await self._totals(conn, org_id, spec, d_from, d_to, xs)
        out: dict[str, Any] = {"value": cur[spec.metric], "_empty": not cur["impressions"] and not cur["spend"]}
        if preset != "all":
            days = (d_to - d_from).days + 1
            p_to = d_from - timedelta(days=1)
            p_from = p_to - timedelta(days=days - 1)
            prev = (await self._totals(conn, org_id, spec, p_from, p_to, xs))[spec.metric]
            v = out["value"]
            out.update(
                previous=prev,
                previous_from=p_from.isoformat(),
                previous_to=p_to.isoformat(),
                change_pct=round((v - prev) / prev * 100, 1) if v is not None and prev else None,
            )
        return out

    async def _line(self, conn, org_id, spec, d_from, d_to, xs: list[FieldDef] = ()) -> dict[str, Any]:
        days = (d_to - d_from).days + 1
        grain = spec.group if spec.group != "auto" else "day"
        if grain == "day" and days > MAX_POINTS:
            grain = "week"
        if grain == "week" and len(_buckets(d_from, d_to, "week")) > MAX_POINTS:
            grain = "month"
        buckets = _buckets(d_from, d_to, grain)
        d, c = data_daily.c, data_campaigns.c
        bucket = d.day if grain == "day" else cast(func.date_trunc(grain, d.day), Date)
        keys = [bucket.label("b")] + ([c.platform.label("s")] if spec.split_by else [])
        joined, where = self._from_where(org_id, spec, d_from, d_to)
        rows = (
            await conn.execute(select(*keys, *self._sums(xs)).select_from(joined).where(where).group_by(*keys))
        ).all()
        found: dict[str, dict[date, dict[str, Any]]] = {}
        for r in rows:
            b = r.b if isinstance(r.b, date) and not isinstance(r.b, datetime) else r.b.date()
            found.setdefault(r.s if spec.split_by else spec.metric, {})[b] = _metrics(r, xs)
        zero = _derived(_empty_totals())  # a day with nothing stored: 0 spend, no CPA
        for fd in xs:  # an extra field: 0 if it adds up, otherwise no value
            zero[fd.key] = 0 if fd.aggregation == "sum" else None
        if spec.split_by:
            order = [p for p in PLATFORMS if p in found]
            names = {p: PLATFORM_LABELS[p] for p in order}
        else:
            label = _describe(spec.metric, {fd.key: fd for fd in xs})[0]
            order = [spec.metric]
            names = {spec.metric: label}
        series = [
            {"key": k, "name": names[k], "values": [found.get(k, {}).get(b, zero)[spec.metric] for b in buckets]}
            for k in order
        ] or [
            {
                "key": spec.metric,
                "name": _describe(spec.metric, {fd.key: fd for fd in xs})[0],
                "values": [zero[spec.metric] for _ in buckets],
            }
        ]
        return {"grain": grain, "x": [b.isoformat() for b in buckets], "series": series, "_empty": not rows}

    @staticmethod
    def _group_cols(group: str) -> tuple[Any, Any]:
        c, cl = data_campaigns.c, data_clients.c
        return {
            "campaign": (c.campaign_id, c.name),
            "client": (c.client_id, func.coalesce(cl.name, c.client_id)),
            "platform": (c.platform, c.platform),
        }[group]

    async def _grouped(self, conn, org_id, spec, d_from, d_to, xs: list[FieldDef] = ()) -> list[dict[str, Any]]:
        key, name = self._group_cols(spec.group)
        joined, where = self._from_where(org_id, spec, d_from, d_to)
        rows = (
            await conn.execute(
                select(key.label("k"), name.label("n"), *self._sums(xs))
                .select_from(joined)
                .where(where)
                .group_by(key, name)
                .limit(5000)
            )
        ).all()
        return [
            {
                "key": r.k,
                "name": PLATFORM_LABELS.get(r.n, r.n) if spec.group == "platform" else r.n,
                "raw": _floatify(r._mapping),
                "m": _metrics(r, xs),
            }
            for r in rows
        ]

    @staticmethod
    def _sort(items: list[dict[str, Any]], metric: str) -> list[dict[str, Any]]:
        return sorted(items, key=lambda it: (it["m"][metric] is None, -(it["m"][metric] or 0), it["name"]))

    async def _bar(self, conn, org_id, spec, d_from, d_to, xs: list[FieldDef] = ()) -> dict[str, Any]:
        items = self._sort(await self._grouped(conn, org_id, spec, d_from, d_to, xs), spec.metric)
        bars = [{"key": it["key"], "name": it["name"], "value": it["m"][spec.metric]} for it in items[:MAX_BARS]]
        rest = items[MAX_BARS:]
        if rest:
            if spec.metric in METRICS:
                raw = {k: sum(it["raw"][k] for it in rest) for k in SUMMED}
                other = _derived(raw)[spec.metric]
            else:  # an extra field's rule needs the rows themselves (a weighted average can't be re-added)
                key, _ = self._group_cols(spec.group)
                joined, where = self._from_where(org_id, spec, d_from, d_to)
                fd = next(f for f in xs if f.key == spec.metric)
                top = [it["key"] for it in items[:MAX_BARS]]
                other = _xnum(
                    await conn.scalar(select(extra_expr(fd)).select_from(joined).where(and_(where, key.notin_(top))))
                )
            bars.append({"key": "__other__", "name": f"Other ({len(rest)})", "value": other, "other": True})
        return {"bars": bars, "_empty": not items}

    async def _table(self, conn, org_id, spec, d_from, d_to, xs: list[FieldDef] = ()) -> dict[str, Any]:
        items = self._sort(await self._grouped(conn, org_id, spec, d_from, d_to, xs), "spend")
        totals = await self._totals(conn, org_id, spec, d_from, d_to, xs)
        extra = [fd for fd in xs if fd.key in (spec.fields or [])]
        out = {
            "columns": list(METRICS) + [fd.key for fd in extra],
            "column_labels": {fd.key: fd.label for fd in extra},
            "column_units": {fd.key: fd.unit for fd in extra},
            "rows": [{"key": it["key"], "name": it["name"], **it["m"]} for it in items[:MAX_TABLE_ROWS]],
            "totals": totals,
            "_empty": not items,
        }
        if len(items) > MAX_TABLE_ROWS:
            out["rows_truncated"] = True
        return out

    # ------------------------------------------------------------------ fields for the chat

    async def find_fields(self, org_id: uuid.UUID, query: str = "", limit: int = 25) -> dict[str, Any]:
        """Catalogue fields whose name, key, file headers or platforms match the query words (all of them)."""
        async with self.db.connect() as conn:
            rows = (
                await conn.execute(
                    select(data_fields).where(and_(data_fields.c.org_id == org_id, data_fields.c.hidden.is_(False)))
                )
            ).all()
        words = norm(query).split()
        synonyms: dict[str, list[str]] = {}  # the platforms' other names for a known field ("impression share")
        for name, fd in KNOWN.items():
            synonyms.setdefault(fd.key, []).append(name)

        def text(r: Any) -> str:
            parts = [r.label, r.field_key.replace("_", " "), *(r.aliases or []), *(r.platforms or [])]
            return norm(" ".join(parts + synonyms.get(r.field_key, [])))

        hits = [r for r in rows if all(w in text(r) for w in words)]
        hits.sort(key=lambda r: (not any(w in norm(r.label) for w in words), r.label.lower()))
        core = [k for k in METRICS if all(w in norm(f"{k.replace('_', ' ')} {METRICS[k][0]}") for w in words)]
        return {
            "fields": [
                {
                    "key": r.field_key,
                    "label": r.label,
                    "unit": r.unit,
                    "how_it_adds_up": FieldDef(r.field_key, r.label, r.unit, r.aggregation, r.weight).how(),
                    "platforms": r.platforms,
                }
                for r in hits[:limit]
            ],
            "matches": len(hits),
            "fields_in_catalogue": len(rows),
            "core_measures_matching": core,
            **({} if rows else {"note": "Only the core measures are stored; no other columns have been imported."}),
        }

    async def metrics(
        self,
        org_id: uuid.UUID,
        keys: list[str],
        rng: RangeSpec,
        *,
        currency: str,
        today: date,
        breakdown: str = "none",
        client_id: str | None = None,
        campaign_id: str | None = None,
        platform: str | None = None,
    ) -> dict[str, Any]:
        """Any fields (core or extra) for a date range, optionally by campaign, client, platform or day."""
        spec = ChartSpec(kind="number", client_id=client_id, campaign_id=campaign_id, platform=platform)
        async with self.db.connect() as conn:
            d_from, d_to = await self._range(conn, org_id, rng, today)
            scope = await self._scope(conn, org_id, spec)
            defs = await self.resolve(conn, org_id, keys)
            xs = list(defs.values())
            as_of = await conn.scalar(select(func.max(data_daily.c.updated_at)).where(data_daily.c.org_id == org_id))
            totals = await self._totals(conn, org_id, spec, d_from, d_to, xs)
            rows: list[dict[str, Any]] = []
            truncated = False
            if breakdown == "day":
                joined, where = self._from_where(org_id, spec, d_from, d_to)
                res = (
                    await conn.execute(
                        select(data_daily.c.day.label("k"), *self._sums(xs))
                        .select_from(joined)
                        .where(where)
                        .group_by(data_daily.c.day)
                        .order_by(data_daily.c.day)
                    )
                ).all()
                rows = [{"day": r.k.isoformat(), **{k: _metrics(r, xs)[k] for k in keys}} for r in res]
            elif breakdown in ("campaign", "client", "platform"):
                items = self._sort(
                    await self._grouped(conn, org_id, spec.model_copy(update={"group": breakdown}), d_from, d_to, xs),
                    "spend",
                )
                rows = [{breakdown: it["name"], **{k: it["m"][k] for k in keys}} for it in items]
            if len(rows) > MAX_POINTS:
                rows, truncated = rows[:MAX_POINTS], True
        out: dict[str, Any] = {
            "data_as_of": as_of.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if as_of else None,
            "currency": currency,
            "date_range": {"from": d_from.isoformat(), "to": d_to.isoformat()},
            "scope": scope or "all clients",
            "fields": [
                {
                    "key": k,
                    "label": _describe(k, defs)[0],
                    "unit": _describe(k, defs)[1],
                    "how_it_adds_up": defs[k].how() if k in defs else "from the totals",
                }
                for k in keys
            ],
            "totals": {k: totals[k] for k in keys},
            "rows": rows,
        }
        if truncated:
            out["rows_truncated"] = True
        if not totals["impressions"] and not totals["spend"]:
            out["note"] = "No results are stored for this date range."
        return out

    # ------------------------------------------------------------------ dashboards

    @staticmethod
    def _dashboard_json(row: Any) -> dict[str, Any]:
        return {
            "dashboard_id": str(row.dashboard_id),
            "name": row.name,
            "filters": row.filters,
            "tiles": row.tiles,
            "updated_at": row.updated_at.isoformat(),
        }

    @staticmethod
    def _tiles(tiles: list[ChartSpec]) -> list[dict[str, Any]]:
        if len(tiles) > MAX_TILES:
            raise DataError(f"a dashboard can have up to {MAX_TILES} tiles")
        out = []
        for t in tiles:
            tile_id = getattr(t, "id", None) or uuid.uuid4().hex[:12]
            out.append({"id": tile_id, **t.model_dump(exclude_none=True, exclude={"id"})})
        return out

    async def list_dashboards(self, org_id: uuid.UUID) -> list[dict[str, Any]]:
        t = data_dashboards.c
        async with self.db.connect() as conn:
            rows = (
                await conn.execute(
                    select(t.dashboard_id, t.name, t.tiles, t.updated_at)
                    .where(t.org_id == org_id)
                    .order_by(t.created_at, t.name)
                )
            ).all()
        return [
            {
                "dashboard_id": str(r.dashboard_id),
                "name": r.name,
                "tiles": len(r.tiles),
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ]

    async def create_dashboard(
        self, org_id: uuid.UUID, user_id: uuid.UUID, name: str, starter: bool = False
    ) -> dict[str, Any]:
        tiles = self._tiles([ChartSpec(**t) for t in STARTER_TILES] if starter else [])
        async with self.db.begin() as conn:
            count = await conn.scalar(
                select(func.count()).select_from(data_dashboards).where(data_dashboards.c.org_id == org_id)
            )
            if count >= MAX_DASHBOARDS:
                raise DataError(f"an organisation can have up to {MAX_DASHBOARDS} dashboards")
            row = (
                await conn.execute(
                    data_dashboards.insert()
                    .values(
                        org_id=org_id,
                        dashboard_id=uuid.uuid4(),
                        name=name.strip()[:120],
                        filters=DashboardFilters().model_dump(mode="json"),
                        tiles=tiles,
                        created_by=user_id,
                    )
                    .returning(*data_dashboards.c)
                )
            ).one()
        return self._dashboard_json(row)

    async def get_dashboard(self, org_id: uuid.UUID, dashboard_id: uuid.UUID) -> dict[str, Any]:
        t = data_dashboards.c
        async with self.db.connect() as conn:
            row = (
                await conn.execute(
                    select(data_dashboards).where(and_(t.org_id == org_id, t.dashboard_id == dashboard_id))
                )
            ).first()
        if row is None:
            raise NotFound("dashboard not found")
        return self._dashboard_json(row)

    async def update_dashboard(
        self,
        org_id: uuid.UUID,
        dashboard_id: uuid.UUID,
        name: str | None = None,
        filters: DashboardFilters | None = None,
        tiles: list[Tile] | None = None,
    ) -> dict[str, Any]:
        values: dict[str, Any] = {"updated_at": func.now()}
        if name is not None:
            values["name"] = name.strip()[:120]
        if filters is not None:
            values["filters"] = filters.model_dump(mode="json")
        if tiles is not None:
            values["tiles"] = self._tiles(tiles)
        t = data_dashboards.c
        async with self.db.begin() as conn:
            row = (
                await conn.execute(
                    data_dashboards.update()
                    .where(and_(t.org_id == org_id, t.dashboard_id == dashboard_id))
                    .values(**values)
                    .returning(*data_dashboards.c)
                )
            ).first()
        if row is None:
            raise NotFound("dashboard not found")
        return self._dashboard_json(row)

    async def add_tile(self, org_id: uuid.UUID, dashboard_id: uuid.UUID, tile: ChartSpec) -> dict[str, Any]:
        t = data_dashboards.c
        async with self.db.begin() as conn:
            row = (
                await conn.execute(
                    select(t.tiles).where(and_(t.org_id == org_id, t.dashboard_id == dashboard_id)).with_for_update()
                )
            ).first()
            if row is None:
                raise NotFound("dashboard not found")
            tiles = [*row.tiles, *self._tiles([tile])]
            if len(tiles) > MAX_TILES:
                raise DataError(f"a dashboard can have up to {MAX_TILES} tiles")
            updated = (
                await conn.execute(
                    data_dashboards.update()
                    .where(and_(t.org_id == org_id, t.dashboard_id == dashboard_id))
                    .values(tiles=tiles, updated_at=func.now())
                    .returning(*data_dashboards.c)
                )
            ).one()
        return self._dashboard_json(updated)

    async def delete_dashboard(self, org_id: uuid.UUID, dashboard_id: uuid.UUID) -> None:
        t = data_dashboards.c
        async with self.db.begin() as conn:
            res = await conn.execute(
                data_dashboards.delete().where(and_(t.org_id == org_id, t.dashboard_id == dashboard_id))
            )
        if not res.rowcount:
            raise NotFound("dashboard not found")


STARTER_TILES: list[dict[str, Any]] = [
    {"kind": "number", "metric": "spend"},
    {"kind": "number", "metric": "conversions"},
    {"kind": "number", "metric": "cpa"},
    {"kind": "number", "metric": "roas"},
    {"kind": "line", "metric": "spend"},
    {"kind": "line", "metric": "conversions", "split_by": "platform"},
    {"kind": "bar", "metric": "spend", "group": "client"},
    {"kind": "bar", "metric": "roas", "group": "campaign"},
    {"kind": "table", "group": "campaign"},
]


def _describe(metric: str, defs: dict[str, FieldDef]) -> tuple[str, str, bool | None]:
    """(label, unit, whether a rise is good) for a core measure or an extra field."""
    if metric in METRICS:
        return METRICS[metric]
    fd = defs[metric]
    return fd.label, fd.unit, None


def _title(spec: ChartSpec, grain: str | None, scope: str | None, label: str) -> str:
    if spec.kind == "number":
        title = label
    elif spec.kind == "line":
        title = f"{label} by {grain or 'day'}" + (" and platform" if spec.split_by else "")
    elif spec.kind == "bar":
        title = f"{label} by {spec.group}"
    else:
        title = f"Results by {spec.group}"
    return f"{title} · {scope}" if scope else title


# --------------------------------------------------------------------------- the chat tool


def chart_tool(charts: Charts) -> Tool:
    date_prop = {"type": "string", "format": "date", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

    async def handler(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        spec_args = {k: v for k, v in args.items() if k not in ("date_from", "date_to") and v is not None}
        try:
            spec = ChartSpec(**spec_args)
            rng = RangeSpec(preset="custom", date_from=args["date_from"], date_to=args["date_to"])
        except ValidationError as exc:
            raise ToolInputError(first_error(exc)) from exc
        try:
            return await charts.run(ctx.org_id, spec, rng, currency=ctx.org_currency, today=org_today(ctx.org_timezone))
        except DataError as exc:
            hint = "" if "field" in str(exc) else " (use list_clients / list_campaigns)"
            raise ToolInputError(f"{exc}{hint}") from exc

    return Tool(
        name="show_chart",
        label="Drawing a chart",
        group="reporting",
        emits="chart",
        description=(
            "Show the user a chart of their campaign data; it appears with your answer. Use it when they ask for a "
            "chart, graph, trend or visual, or when a trend over time is the answer. kind: line = a measure over "
            "time (group day/week/month; split_by platform to compare platforms), bar = a measure by campaign, "
            "client or platform, number = one figure with the change against the period before. The user sees the "
            "chart itself; you get a summary of it. Say the main point in a sentence or two, and never write out "
            "the chart's data, JSON or a list of its values."
        ),
        parameters={
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["line", "bar", "number"]},
                "metric": {
                    "type": "string",
                    "pattern": KEY,
                    "description": "A core measure (" + ", ".join(METRICS) + ") or a field key from find_fields.",
                },
                "group": {"type": "string", "enum": ["day", "week", "month", "campaign", "client", "platform"]},
                "split_by": {"type": "string", "enum": ["platform"]},
                "client_id": {"type": "string"},
                "campaign_id": {"type": "string"},
                "platform": {"type": "string", "enum": list(PLATFORMS)},
                "date_from": date_prop,
                "date_to": date_prop,
                "title": {"type": "string", "maxLength": 120},
            },
            "required": ["kind", "metric", "date_from", "date_to"],
            "additionalProperties": False,
        },
        handler=handler,
        model_result=chart_for_model,
    )


def _point(x: str, v: Any) -> dict[str, Any]:
    return {"date" if len(x) == 10 else "period": x, "value": v}


def chart_for_model(data: dict[str, Any]) -> dict[str, Any]:
    """What the model learns from show_chart: that the chart is on screen, and its key figures. Not the widget's
    data: models given a chart spec tend to paste it into the answer."""
    out: dict[str, Any] = {
        "shown_to_user": f'The {data["kind"]} chart "{data["title"]}" is displayed under your answer.',
        "instructions": "Don't repeat the chart's data, JSON or a list of its values, and don't point to the "
        "chart. Say the main point in a sentence or two (for example the peak, the trend, or days with no results).",
    }
    for k in ("metric_label", "unit", "currency", "date_from", "date_to", "data_as_of"):
        if data.get(k):
            out[k] = data[k]
    if data.get("note"):
        out["note"] = data["note"]
    if data["kind"] == "number":
        out.update({k: data[k] for k in ("value", "previous", "change_pct") if k in data})
    elif data["kind"] == "bar":
        out["bars"] = [{"name": b["name"], "value": b["value"]} for b in data.get("bars", [])]
    elif data["kind"] == "line":
        xs = data.get("x", [])
        series = []
        for s in data.get("series", []):
            pts = [(x, v) for x, v in zip(xs, s["values"], strict=False) if v is not None]
            with_results = [(x, v) for x, v in pts if v]
            item: dict[str, Any] = {"name": s["name"], "points": len(xs)}
            if with_results:
                item["highest"] = _point(*max(with_results, key=lambda p: p[1]))
                item["lowest"] = _point(*min(with_results, key=lambda p: p[1]))
                item["first"] = _point(*with_results[0])
                item["last"] = _point(*with_results[-1])
            if data["metric"] in SUMMED:
                item["total"] = round(sum(v for _, v in pts), 2)
            empty = len(xs) - len(with_results)
            if empty:
                item["points_with_no_results"] = empty
            series.append(item)
        out["grain"] = data.get("grain")
        out["series"] = series
    return out


def field_tools(charts: Charts) -> list[Tool]:
    """find_fields and get_metrics: the chat's way into every column the organisation has imported."""
    date_prop = {"type": "string", "format": "date", "pattern": r"^\d{4}-\d{2}-\d{2}$"}

    async def find(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        return await charts.find_fields(ctx.org_id, args.get("query") or "")

    async def get(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
        try:
            rng = RangeSpec(preset="custom", date_from=args["date_from"], date_to=args["date_to"])
        except ValidationError as exc:
            raise ToolInputError(first_error(exc)) from exc
        try:
            return await charts.metrics(
                ctx.org_id,
                list(dict.fromkeys(args["fields"])),
                rng,
                currency=ctx.org_currency,
                today=org_today(ctx.org_timezone),
                breakdown=args.get("breakdown") or "none",
                client_id=args.get("client_id"),
                campaign_id=args.get("campaign_id"),
                platform=args.get("platform"),
            )
        except DataError as exc:
            hint = "" if "field" in str(exc) else " (use list_clients / list_campaigns)"
            raise ToolInputError(f"{exc}{hint}") from exc

    return [
        Tool(
            name="find_fields",
            label="Looking up the available fields",
            group="reporting",
            description=(
                "Search the fields stored for this organisation beyond the core measures: every column imported "
                "from the ad platforms (impression share, reach, frequency, video views, quality score, leads, "
                "landing page views, …). Returns field keys for get_metrics and show_chart, and how each adds up. "
                "Search here before saying a figure isn't available."
            ),
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string", "maxLength": 100}},
                "additionalProperties": False,
            },
            handler=find,
        ),
        Tool(
            name="get_metrics",
            label="Looking up the figures",
            group="reporting",
            description=(
                "Figures for any fields (core measures or keys from find_fields) over a date range, for all "
                "clients or one client, campaign or platform; optionally by campaign, client, platform or day. "
                "Each field is combined by its own rule (summed, weighted average, latest value, or not "
                "combinable across days, like reach)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "fields": {
                        "type": "array",
                        "items": {"type": "string", "pattern": KEY},
                        "minItems": 1,
                        "maxItems": 10,
                    },
                    "date_from": date_prop,
                    "date_to": date_prop,
                    "client_id": {"type": "string"},
                    "campaign_id": {"type": "string"},
                    "platform": {"type": "string", "enum": list(PLATFORMS)},
                    "breakdown": {"type": "string", "enum": ["none", "campaign", "client", "platform", "day"]},
                },
                "required": ["fields", "date_from", "date_to"],
                "additionalProperties": False,
            },
            handler=get,
        ),
    ]


__all__ = [
    "METRICS",
    "ChartSpec",
    "Charts",
    "DashboardFilters",
    "RangeSpec",
    "Tile",
    "chart_tool",
    "field_tools",
    "first_error",
]
