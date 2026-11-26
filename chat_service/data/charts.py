"""Charts and dashboards over an organisation's stored campaign data.

One query engine serves the chat's ``show_chart`` tool and the Dashboards tab, so a chart in an answer and the same
tile on a dashboard always show the same figures. Ratios (CTR, CPC, CPM, CPA, ROAS) are worked out from the summed
spend, clicks, impressions, conversions and revenue of each bar or point, never averaged.

Four kinds of chart:
* ``number``: one figure for the date range, with the change against the same number of days just before it.
* ``line``: a measure over time (by day, week or month), optionally one line per platform.
* ``bar``: a measure by campaign, client or platform; the biggest ten, the rest added up as "Other".
* ``table``: every measure by campaign, client or platform.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Date, and_, cast, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.data.importer import PLATFORM_LABELS, PLATFORMS
from chat_service.data.store import DataError, NotFound, _floatify
from chat_service.db.schema import data_campaigns, data_clients, data_daily, data_dashboards
from chat_service.tools.product import _derived
from chat_service.tools.registry import Tool, ToolContext, ToolInputError

Metric = Literal["spend", "impressions", "clicks", "conversions", "revenue", "ctr_pct", "cpc", "cpm", "cpa", "roas"]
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
    metric: Metric = "spend"
    group: Literal["auto", "day", "week", "month", "campaign", "client", "platform"] | None = None
    split_by: Literal["platform"] | None = None
    client_id: str | None = Field(default=None, max_length=64)
    campaign_id: str | None = Field(default=None, max_length=64)
    platform: Platform | None = None
    title: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _rules(self) -> ChartSpec:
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


def _metrics(row: Any) -> dict[str, Any]:
    return _derived(_floatify(row._mapping if hasattr(row, "_mapping") else row))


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
            label, unit, up_is_good = METRICS[spec.metric]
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
            if spec.kind == "number":
                out.update(await self._number(conn, org_id, spec, d_from, d_to, rng.preset))
                out["up_is_good"] = up_is_good
            elif spec.kind == "line":
                out.update(await self._line(conn, org_id, spec, d_from, d_to))
            elif spec.kind == "bar":
                out.update(await self._bar(conn, org_id, spec, d_from, d_to))
            else:
                out.update(await self._table(conn, org_id, spec, d_from, d_to))
        out["title"] = spec.title or _title(spec, out.get("grain"), scope)
        if out.pop("_empty", False):
            out["note"] = "No results are stored for this date range."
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
    def _sums() -> list[Any]:
        return [func.coalesce(func.sum(getattr(data_daily.c, k)), 0).label(k) for k in SUMMED]

    async def _totals(self, conn, org_id, spec, d_from, d_to) -> dict[str, Any]:
        joined, where = self._from_where(org_id, spec, d_from, d_to)
        return _metrics((await conn.execute(select(*self._sums()).select_from(joined).where(where))).one())

    async def _number(self, conn, org_id, spec, d_from, d_to, preset) -> dict[str, Any]:
        cur = await self._totals(conn, org_id, spec, d_from, d_to)
        out: dict[str, Any] = {"value": cur[spec.metric], "_empty": not cur["impressions"] and not cur["spend"]}
        if preset != "all":
            days = (d_to - d_from).days + 1
            p_to = d_from - timedelta(days=1)
            p_from = p_to - timedelta(days=days - 1)
            prev = (await self._totals(conn, org_id, spec, p_from, p_to))[spec.metric]
            v = out["value"]
            out.update(
                previous=prev,
                previous_from=p_from.isoformat(),
                previous_to=p_to.isoformat(),
                change_pct=round((v - prev) / prev * 100, 1) if v is not None and prev else None,
            )
        return out

    async def _line(self, conn, org_id, spec, d_from, d_to) -> dict[str, Any]:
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
        rows = (await conn.execute(select(*keys, *self._sums()).select_from(joined).where(where).group_by(*keys))).all()
        found: dict[str, dict[date, dict[str, Any]]] = {}
        for r in rows:
            b = r.b if isinstance(r.b, date) and not isinstance(r.b, datetime) else r.b.date()
            found.setdefault(r.s if spec.split_by else spec.metric, {})[b] = _metrics(r)
        zero = _derived(_empty_totals())  # a day with nothing stored: 0 spend, no CPA
        if spec.split_by:
            order = [p for p in PLATFORMS if p in found]
            names = {p: PLATFORM_LABELS[p] for p in order}
        else:
            order = [spec.metric]
            names = {spec.metric: METRICS[spec.metric][0]}
        series = [
            {"key": k, "name": names[k], "values": [found.get(k, {}).get(b, zero)[spec.metric] for b in buckets]}
            for k in order
        ] or [{"key": spec.metric, "name": METRICS[spec.metric][0], "values": [zero[spec.metric] for _ in buckets]}]
        return {"grain": grain, "x": [b.isoformat() for b in buckets], "series": series, "_empty": not rows}

    async def _grouped(self, conn, org_id, spec, d_from, d_to) -> list[dict[str, Any]]:
        c, cl = data_campaigns.c, data_clients.c
        key, name = {
            "campaign": (c.campaign_id, c.name),
            "client": (c.client_id, func.coalesce(cl.name, c.client_id)),
            "platform": (c.platform, c.platform),
        }[spec.group]
        joined, where = self._from_where(org_id, spec, d_from, d_to)
        rows = (
            await conn.execute(
                select(key.label("k"), name.label("n"), *self._sums())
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
            }
            for r in rows
        ]

    @staticmethod
    def _sort(items: list[dict[str, Any]], metric: str) -> list[dict[str, Any]]:
        for it in items:
            it["m"] = _derived(it["raw"])
        return sorted(items, key=lambda it: (it["m"][metric] is None, -(it["m"][metric] or 0), it["name"]))

    async def _bar(self, conn, org_id, spec, d_from, d_to) -> dict[str, Any]:
        items = self._sort(await self._grouped(conn, org_id, spec, d_from, d_to), spec.metric)
        bars = [{"key": it["key"], "name": it["name"], "value": it["m"][spec.metric]} for it in items[:MAX_BARS]]
        rest = items[MAX_BARS:]
        if rest:
            raw = {k: sum(it["raw"][k] for it in rest) for k in SUMMED}
            bars.append(
                {"key": "__other__", "name": f"Other ({len(rest)})", "value": _derived(raw)[spec.metric], "other": True}
            )
        return {"bars": bars, "_empty": not items}

    async def _table(self, conn, org_id, spec, d_from, d_to) -> dict[str, Any]:
        items = self._sort(await self._grouped(conn, org_id, spec, d_from, d_to), "spend")
        totals = await self._totals(conn, org_id, spec, d_from, d_to)
        out = {
            "columns": list(METRICS),
            "rows": [{"key": it["key"], "name": it["name"], **it["m"]} for it in items[:MAX_TABLE_ROWS]],
            "totals": totals,
            "_empty": not items,
        }
        if len(items) > MAX_TABLE_ROWS:
            out["rows_truncated"] = True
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


def _title(spec: ChartSpec, grain: str | None, scope: str | None) -> str:
    label = METRICS[spec.metric][0]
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
            raise ToolInputError(f"{exc} (use list_clients / list_campaigns)") from exc

    return Tool(
        name="show_chart",
        label="Drawing a chart",
        group="reporting",
        emits="chart",
        description=(
            "Show the user a chart of their campaign data; it appears with your answer. Use it when they ask for a "
            "chart, graph, trend or visual, or when a trend over time is the answer. kind: line = a measure over "
            "time (group day/week/month; split_by platform to compare platforms), bar = a measure by campaign, "
            "client or platform, number = one figure with the change against the period before. Returns the "
            "charted figures: describe the main point in a sentence or two instead of repeating every value."
        ),
        parameters={
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["line", "bar", "number"]},
                "metric": {"type": "string", "enum": list(METRICS)},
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
    )


__all__ = ["METRICS", "ChartSpec", "Charts", "DashboardFilters", "RangeSpec", "Tile", "chart_tool", "first_error"]
