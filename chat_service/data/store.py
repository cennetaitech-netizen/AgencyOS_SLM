"""Each organisation's stored campaign data, and the product adapter that lets the chat read it.

``DataStore`` owns the data_* tables: manual entry, file imports (preview → commit) and sample data.
``StoreProductAPI`` answers the chat's product tools (list_clients, get_campaign_performance, …) from those tables,
with the same response shapes as the product API contract, so the engine, grounding check and evals don't change.
Every query is scoped to one org_id.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.data.importer import (
    PLATFORMS,
    CheckResult,
    ImportFileError,
    Table,
    check,
    norm,
    slug_id,
)
from chat_service.db.schema import data_campaigns, data_clients, data_daily, data_imports, data_write_log
from chat_service.tools.product import MockProductAPI, ProductWriteConflict, _derived
from chat_service.tools.registry import ToolContext, ToolInputError

STATUSES = ("active", "paused", "ended")
MAX_BREAKDOWN_ROWS = 62
BATCH = 1000
NO_DATA_NOTE = "No campaign data has been added for this organisation yet. An admin can import a file in the Data tab."


class DataError(ValueError):
    """A request the store refuses (shown to the user as a 422 or 404)."""


class NotFound(DataError):
    pass


def _f(v: Any) -> Any:
    """JSON-friendly numbers and dates."""
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, date | datetime):
        return v.isoformat()
    return v


def _campaign_json(row: Any) -> dict[str, Any]:
    return {
        "campaign_id": row.campaign_id,
        "client_id": row.client_id,
        "name": row.name,
        "platform": row.platform,
        "status": row.status,
        "budget": _f(row.budget),
        "flight_start": _f(row.flight_start),
        "flight_end": _f(row.flight_end),
    }


class DataStore:
    def __init__(self, db: AsyncEngine) -> None:
        self.db = db

    # ------------------------------------------------------------------ overview

    async def summary(self, org_id: uuid.UUID) -> dict[str, Any]:
        async with self.db.connect() as conn:
            clients = await conn.scalar(
                select(func.count()).select_from(data_clients).where(data_clients.c.org_id == org_id)
            )
            camps = await conn.scalar(
                select(func.count()).select_from(data_campaigns).where(data_campaigns.c.org_id == org_id)
            )
            d = (
                await conn.execute(
                    select(
                        func.count(),
                        func.min(data_daily.c.day),
                        func.max(data_daily.c.day),
                        func.max(data_daily.c.updated_at),
                        func.coalesce(func.sum(data_daily.c.spend), 0),
                    ).where(data_daily.c.org_id == org_id)
                )
            ).one()
        return {
            "clients": clients,
            "campaigns": camps,
            "daily_rows": d[0],
            "date_from": _f(d[1]),
            "date_to": _f(d[2]),
            "updated_at": _f(d[3]),
            "total_spend": _f(d[4]),
        }

    async def data_as_of(self, org_id: uuid.UUID) -> str | None:
        async with self.db.connect() as conn:
            ts = await conn.scalar(select(func.max(data_daily.c.updated_at)).where(data_daily.c.org_id == org_id))
            if ts is None:
                ts = await conn.scalar(
                    select(func.max(data_campaigns.c.updated_at)).where(data_campaigns.c.org_id == org_id)
                )
        return ts.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if ts else None

    # ------------------------------------------------------------------ clients

    async def list_clients(self, org_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(
                    data_clients.c.client_id,
                    data_clients.c.name,
                    select(func.count())
                    .select_from(data_campaigns)
                    .where(
                        and_(data_campaigns.c.org_id == org_id, data_campaigns.c.client_id == data_clients.c.client_id)
                    )
                    .scalar_subquery()
                    .label("campaigns"),
                )
                .where(data_clients.c.org_id == org_id)
                .order_by(data_clients.c.name)
            )
            return [{"client_id": r.client_id, "name": r.name, "campaigns": r.campaigns} for r in rows]

    async def create_client(self, org_id: uuid.UUID, name: str) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise DataError("Give the client a name.")
        async with self.db.begin() as conn:
            existing = await self._client_by_name(conn, org_id, name)
            if existing:
                raise DataError(f"A client called {existing[1]!r} already exists.")
            client_id = slug_id("cl", name)
            await conn.execute(data_clients.insert().values(org_id=org_id, client_id=client_id, name=name))
        return {"client_id": client_id, "name": name, "campaigns": 0}

    async def rename_client(self, org_id: uuid.UUID, client_id: str, name: str) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise DataError("Give the client a name.")
        async with self.db.begin() as conn:
            other = await self._client_by_name(conn, org_id, name)
            if other and other[0] != client_id:
                raise DataError(f"A client called {other[1]!r} already exists.")
            res = await conn.execute(
                update(data_clients)
                .where(and_(data_clients.c.org_id == org_id, data_clients.c.client_id == client_id))
                .values(name=name, updated_at=func.now())
            )
            if not res.rowcount:
                raise NotFound("client not found")
        return {"client_id": client_id, "name": name}

    async def delete_client(self, org_id: uuid.UUID, client_id: str) -> dict[str, int]:
        """Delete a client with all its campaigns and their daily results."""
        async with self.db.begin() as conn:
            camp_ids = select(data_campaigns.c.campaign_id).where(
                and_(data_campaigns.c.org_id == org_id, data_campaigns.c.client_id == client_id)
            )
            daily = await conn.execute(
                delete(data_daily).where(and_(data_daily.c.org_id == org_id, data_daily.c.campaign_id.in_(camp_ids)))
            )
            camps = await conn.execute(
                delete(data_campaigns).where(
                    and_(data_campaigns.c.org_id == org_id, data_campaigns.c.client_id == client_id)
                )
            )
            res = await conn.execute(
                delete(data_clients).where(and_(data_clients.c.org_id == org_id, data_clients.c.client_id == client_id))
            )
            if not res.rowcount:
                raise NotFound("client not found")
        return {"campaigns": camps.rowcount, "daily_rows": daily.rowcount}

    @staticmethod
    async def _client_by_name(conn, org_id: uuid.UUID, name: str) -> tuple[str, str] | None:
        rows = await conn.execute(
            select(data_clients.c.client_id, data_clients.c.name).where(data_clients.c.org_id == org_id)
        )
        key = norm(name)
        return next(((r.client_id, r.name) for r in rows if norm(r.name) == key), None)

    # ------------------------------------------------------------------ campaigns

    async def list_campaigns(
        self, org_id: uuid.UUID, client_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        q = select(data_campaigns).where(data_campaigns.c.org_id == org_id)
        if client_id:
            q = q.where(data_campaigns.c.client_id == client_id)
        if status:
            q = q.where(data_campaigns.c.status == status)
        async with self.db.connect() as conn:
            rows = await conn.execute(q.order_by(data_campaigns.c.client_id, data_campaigns.c.name))
            return [_campaign_json(r) for r in rows]

    async def get_campaign(self, org_id: uuid.UUID, campaign_id: str) -> dict[str, Any]:
        async with self.db.connect() as conn:
            row = (
                await conn.execute(
                    select(data_campaigns).where(
                        and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == campaign_id)
                    )
                )
            ).first()
        if row is None:
            raise NotFound(f"campaign {campaign_id!r} not found")
        return _campaign_json(row)

    async def save_campaign(
        self, org_id: uuid.UUID, fields: dict[str, Any], campaign_id: str | None = None
    ) -> dict[str, Any]:
        """Create (campaign_id None) or update a campaign. ``fields``: client_id, name, platform, status, budget,
        flight_start, flight_end; on update only the keys given change."""
        values = {
            k: v
            for k, v in fields.items()
            if k in ("client_id", "name", "platform", "status", "budget", "flight_start", "flight_end")
        }
        if "name" in values:
            values["name"] = (values["name"] or "").strip()
            if not values["name"]:
                raise DataError("Give the campaign a name.")
        if "platform" in values and values["platform"] not in PLATFORMS:
            raise DataError("Choose a platform from the list.")
        if "status" in values and values["status"] not in STATUSES:
            raise DataError("Status must be active, paused or ended.")
        if values.get("budget") is not None and Decimal(str(values["budget"])) < 0:
            raise DataError("Budget can't be negative.")
        async with self.db.begin() as conn:
            if "client_id" in values:
                ok = await conn.scalar(
                    select(func.count()).where(
                        and_(data_clients.c.org_id == org_id, data_clients.c.client_id == values["client_id"])
                    )
                )
                if not ok:
                    raise DataError("Choose an existing client (or add the client first).")
            if campaign_id is None:
                for k in ("client_id", "name", "platform"):
                    if not values.get(k):
                        raise DataError(f"{k.replace('_id', '')} is required.")
                client_name = await conn.scalar(
                    select(data_clients.c.name).where(
                        and_(data_clients.c.org_id == org_id, data_clients.c.client_id == values["client_id"])
                    )
                )
                campaign_id = slug_id("cmp", client_name or "", values["name"])
                exists = await conn.scalar(
                    select(func.count()).where(
                        and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == campaign_id)
                    )
                )
                if exists:
                    raise DataError("That client already has a campaign with this name.")
                await conn.execute(data_campaigns.insert().values(org_id=org_id, campaign_id=campaign_id, **values))
            else:
                res = await conn.execute(
                    update(data_campaigns)
                    .where(and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == campaign_id))
                    .values(**values, updated_at=func.now())
                )
                if not res.rowcount:
                    raise NotFound("campaign not found")
            start, end = (
                await conn.execute(
                    select(data_campaigns.c.flight_start, data_campaigns.c.flight_end).where(
                        and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == campaign_id)
                    )
                )
            ).one()
            if start and end and end < start:
                raise DataError("The flight end date is before the start date.")
        return await self.get_campaign(org_id, campaign_id)

    async def delete_campaign(self, org_id: uuid.UUID, campaign_id: str) -> dict[str, int]:
        async with self.db.begin() as conn:
            daily = await conn.execute(
                delete(data_daily).where(and_(data_daily.c.org_id == org_id, data_daily.c.campaign_id == campaign_id))
            )
            res = await conn.execute(
                delete(data_campaigns).where(
                    and_(data_campaigns.c.org_id == org_id, data_campaigns.c.campaign_id == campaign_id)
                )
            )
            if not res.rowcount:
                raise NotFound("campaign not found")
        return {"daily_rows": daily.rowcount}

    # ------------------------------------------------------------------ daily results

    async def list_daily(self, org_id: uuid.UUID, campaign_id: str, limit: int = 62) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(data_daily)
                .where(and_(data_daily.c.org_id == org_id, data_daily.c.campaign_id == campaign_id))
                .order_by(data_daily.c.day.desc())
                .limit(limit)
            )
            return [
                {
                    "day": _f(r.day),
                    **{m: _f(getattr(r, m)) for m in ("impressions", "clicks", "spend", "conversions", "revenue")},
                }
                for r in rows
            ]

    async def put_daily(self, org_id: uuid.UUID, campaign_id: str, day: date, metrics: dict[str, Any]) -> dict:
        await self.get_campaign(org_id, campaign_id)  # 404 if it isn't this org's
        vals = {m: metrics.get(m) or 0 for m in ("impressions", "clicks", "spend", "conversions", "revenue")}
        if any(Decimal(str(v)) < 0 for v in vals.values()):
            raise DataError("Figures can't be negative.")
        async with self.db.begin() as conn:
            stmt = pg_insert(data_daily).values(org_id=org_id, campaign_id=campaign_id, day=day, import_id=None, **vals)
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=["org_id", "campaign_id", "day"],
                    set_={**vals, "import_id": None, "updated_at": func.now()},
                )
            )
        return {"campaign_id": campaign_id, "day": day.isoformat(), **{k: _f(Decimal(str(v))) for k, v in vals.items()}}

    async def delete_daily(self, org_id: uuid.UUID, campaign_id: str, day: date) -> None:
        async with self.db.begin() as conn:
            res = await conn.execute(
                delete(data_daily).where(
                    and_(
                        data_daily.c.org_id == org_id, data_daily.c.campaign_id == campaign_id, data_daily.c.day == day
                    )
                )
            )
            if not res.rowcount:
                raise NotFound("no results saved for that campaign and day")

    # ------------------------------------------------------------------ imports

    async def _existing_campaign_keys(self, conn, org_id: uuid.UUID) -> set[tuple[str, str]]:
        rows = await conn.execute(
            select(data_clients.c.name, data_campaigns.c.name)
            .select_from(
                data_campaigns.join(
                    data_clients,
                    and_(
                        data_clients.c.org_id == data_campaigns.c.org_id,
                        data_clients.c.client_id == data_campaigns.c.client_id,
                    ),
                )
            )
            .where(data_campaigns.c.org_id == org_id)
        )
        keys = set()
        for c, n in rows:
            keys.add((norm(c), norm(n)))
            keys.add(("*", norm(n)))  # for files without a client column: the client is chosen at import
        return keys

    async def create_import(
        self, org_id: uuid.UUID, user_id: uuid.UUID, user_name: str, filename: str, table: Table
    ) -> dict[str, Any]:
        result = check(table)  # a missing date/campaign/spend column shows in the report as 'blocking'
        import_id = uuid.uuid4()
        async with self.db.begin() as conn:
            report = result.report(await self._existing_campaign_keys(conn, org_id))
            await conn.execute(
                data_imports.insert().values(
                    id=import_id,
                    org_id=org_id,
                    user_id=user_id,
                    user_name=user_name[:120],
                    filename=filename[:255],
                    raw=table.to_json(),
                    mapping=result.mapping,
                    summary=report,
                )
            )
        return {"import_id": str(import_id), "filename": filename, "status": "preview", **report}

    async def _load_import(self, conn, org_id: uuid.UUID, import_id: uuid.UUID, for_update: bool = False):
        q = select(data_imports).where(and_(data_imports.c.id == import_id, data_imports.c.org_id == org_id))
        row = (await conn.execute(q.with_for_update() if for_update else q)).first()
        if row is None:
            raise NotFound("import not found")
        return row

    async def get_import(self, org_id: uuid.UUID, import_id: uuid.UUID) -> dict[str, Any]:
        async with self.db.connect() as conn:
            row = await self._load_import(conn, org_id, import_id)
        return {"import_id": str(row.id), "filename": row.filename, "status": row.status, **(row.summary or {})}

    async def remap_import(
        self, org_id: uuid.UUID, import_id: uuid.UUID, mapping: dict[str, str | None]
    ) -> dict[str, Any]:
        """Change which file column feeds the given fields (by header name; None = no column), and re-check."""
        async with self.db.begin() as conn:
            row = await self._load_import(conn, org_id, import_id, for_update=True)
            if row.status != "preview":
                raise DataError("This import has already been completed.")
            table = Table.from_json(row.raw)
            idx = dict(row.mapping or {})  # only the fields given change; the rest keep their current column
            for fld, header in mapping.items():
                if header in (None, ""):
                    idx[fld] = None
                elif header in table.header:
                    idx[fld] = table.header.index(header)
                else:
                    raise DataError(f"The file has no column called {header!r}.")
            result = check(table, idx)
            report = result.report(await self._existing_campaign_keys(conn, org_id))
            await conn.execute(
                update(data_imports)
                .where(data_imports.c.id == import_id)
                .values(mapping=result.mapping, summary=report)
            )
        return {"import_id": str(import_id), "filename": row.filename, "status": "preview", **report}

    async def commit_import(
        self,
        org_id: uuid.UUID,
        import_id: uuid.UUID,
        client_name: str | None = None,
        platform: str | None = None,
    ) -> dict[str, Any]:
        """Save the checked rows. ``client_name``/``platform`` fill in files that have no such column.
        Re-importing the same campaign and day replaces the earlier figures."""
        if platform is not None and platform not in PLATFORMS:
            raise DataError("Choose a platform from the list.")
        async with self.db.begin() as conn:
            row = await self._load_import(conn, org_id, import_id, for_update=True)
            if row.status != "preview":
                raise DataError("This import has already been completed.")
            table = Table.from_json(row.raw)
            result: CheckResult = check(table, row.mapping)
            if result.extra.get("blocking"):
                raise DataError(result.extra["blocking"])
            if "client" in result.missing and not (client_name or "").strip():
                raise DataError("The file has no client column: choose which client these campaigns belong to.")
            if "platform" in result.missing and not platform:
                raise DataError("The file has no platform column: choose the platform these campaigns ran on.")
            if not result.rows:
                raise DataError("There are no valid rows to import.")

            clients = {
                norm(r.name): r.client_id
                for r in await conn.execute(
                    select(data_clients.c.client_id, data_clients.c.name).where(data_clients.c.org_id == org_id)
                )
            }
            camps = {
                (r.client_id, norm(r.name)): r.campaign_id
                for r in await conn.execute(
                    select(data_campaigns.c.client_id, data_campaigns.c.name, data_campaigns.c.campaign_id).where(
                        data_campaigns.c.org_id == org_id
                    )
                )
            }
            known_ids = set(camps.values())
            new_clients = new_campaigns = 0
            daily_values = []
            for r in result.rows:
                cname = (r.client_name or client_name or "").strip()
                cid = clients.get(norm(cname))
                if cid is None:
                    cid = slug_id("cl", cname)
                    await conn.execute(
                        pg_insert(data_clients)
                        .values(org_id=org_id, client_id=cid, name=cname)
                        .on_conflict_do_nothing()
                    )
                    clients[norm(cname)] = cid
                    new_clients += 1
                key = (cid, norm(r.campaign_name))
                camp_id = (r.campaign_id[:64] if r.campaign_id else None) or camps.get(key)
                if camp_id is None:
                    camp_id = slug_id("cmp", cname, r.campaign_name)
                if camp_id not in known_ids:
                    await conn.execute(
                        pg_insert(data_campaigns)
                        .values(
                            org_id=org_id,
                            campaign_id=camp_id,
                            client_id=cid,
                            name=r.campaign_name[:200],
                            platform=r.platform or platform or "other",
                            status="active",
                        )
                        .on_conflict_do_nothing()
                    )
                    known_ids.add(camp_id)
                    camps[key] = camp_id
                    new_campaigns += 1
                daily_values.append(
                    {
                        "org_id": org_id,
                        "campaign_id": camp_id,
                        "day": r.day,
                        "impressions": r.impressions,
                        "clicks": r.clicks,
                        "spend": r.spend,
                        "conversions": r.conversions,
                        "revenue": r.revenue,
                        "import_id": import_id,
                    }
                )
            # Two file rows can resolve to the same campaign and day (e.g. ID column and name both given):
            # keep the figures added together rather than letting the second overwrite the first.
            merged: dict[tuple[str, date], dict[str, Any]] = {}
            for v in daily_values:
                k = (v["campaign_id"], v["day"])
                if k in merged:
                    for m in ("impressions", "clicks", "spend", "conversions", "revenue"):
                        merged[k][m] += v[m]
                else:
                    merged[k] = v
            values = list(merged.values())
            for i in range(0, len(values), BATCH):
                stmt = pg_insert(data_daily).values(values[i : i + BATCH])
                await conn.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["org_id", "campaign_id", "day"],
                        set_={
                            "impressions": stmt.excluded.impressions,
                            "clicks": stmt.excluded.clicks,
                            "spend": stmt.excluded.spend,
                            "conversions": stmt.excluded.conversions,
                            "revenue": stmt.excluded.revenue,
                            "import_id": stmt.excluded.import_id,
                            "updated_at": func.now(),
                        },
                    )
                )
            outcome = {
                **(row.summary or {}),
                "imported": {
                    "daily_rows": len(values),
                    "new_clients": new_clients,
                    "new_campaigns": new_campaigns,
                    "rows_rejected": result.rows_rejected,
                    "client_name": client_name if "client" in result.missing else None,
                    "platform": platform if "platform" in result.missing else None,
                },
            }
            await conn.execute(
                update(data_imports)
                .where(data_imports.c.id == import_id)
                .values(status="imported", committed_at=func.now(), raw=None, summary=outcome)
            )
        return {"import_id": str(import_id), "filename": row.filename, "status": "imported", **outcome}

    async def discard_import(self, org_id: uuid.UUID, import_id: uuid.UUID) -> None:
        async with self.db.begin() as conn:
            row = await self._load_import(conn, org_id, import_id, for_update=True)
            if row.status != "preview":
                raise DataError("This import has already been completed.")
            await conn.execute(
                update(data_imports).where(data_imports.c.id == import_id).values(status="discarded", raw=None)
            )

    async def list_imports(self, org_id: uuid.UUID, limit: int = 20) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            rows = await conn.execute(
                select(
                    data_imports.c.id,
                    data_imports.c.filename,
                    data_imports.c.status,
                    data_imports.c.user_name,
                    data_imports.c.created_at,
                    data_imports.c.committed_at,
                    data_imports.c.summary,
                )
                .where(and_(data_imports.c.org_id == org_id, data_imports.c.status != "discarded"))
                .order_by(data_imports.c.created_at.desc())
                .limit(limit)
            )
            out = []
            for r in rows:
                s = r.summary or {}
                out.append(
                    {
                        "import_id": str(r.id),
                        "filename": r.filename,
                        "status": r.status,
                        "by": r.user_name,
                        "created_at": _f(r.created_at),
                        "committed_at": _f(r.committed_at),
                        "date_from": s.get("date_from"),
                        "date_to": s.get("date_to"),
                        "rows_ok": s.get("rows_ok"),
                        "rows_rejected": s.get("rows_rejected"),
                        "imported": s.get("imported"),
                    }
                )
            return out

    # ------------------------------------------------------------------ sample data

    async def load_sample(self, org_id: uuid.UUID, today: date | None = None) -> dict[str, int]:
        """The built-in demo clients and campaigns, with daily results up to yesterday (within each flight).
        Refuses if the org already has data, so it never mixes with real figures."""
        today = today or date.today()
        mock = MockProductAPI(today=today)
        async with self.db.begin() as conn:
            has = await conn.scalar(
                select(func.count()).select_from(data_clients).where(data_clients.c.org_id == org_id)
            )
            if has:
                raise DataError("Sample data can only be loaded into an organisation with no data.")
            for c in mock.clients:
                await conn.execute(
                    data_clients.insert().values(org_id=org_id, client_id=c["client_id"], name=c["name"])
                )
            rows = []
            for c in mock.campaigns:
                start, end = date.fromisoformat(c["flight_start"]), date.fromisoformat(c["flight_end"])
                await conn.execute(
                    data_campaigns.insert().values(
                        org_id=org_id,
                        campaign_id=c["campaign_id"],
                        client_id=c["client_id"],
                        name=c["name"],
                        platform=c["platform"],
                        status=c["status"],
                        budget=c["budget"],
                        flight_start=start,
                        flight_end=end,
                    )
                )
                day = max(start, today - timedelta(days=90))
                while day <= min(end, today - timedelta(days=1)):
                    rows.append(
                        {
                            "org_id": org_id,
                            "campaign_id": c["campaign_id"],
                            "day": day,
                            **mock._daily(c["campaign_id"], day),
                        }
                    )
                    day += timedelta(days=1)
            for i in range(0, len(rows), BATCH):
                await conn.execute(data_daily.insert().values(rows[i : i + BATCH]))
        return {"clients": len(mock.clients), "campaigns": len(mock.campaigns), "daily_rows": len(rows)}

    async def delete_all(self, org_id: uuid.UUID) -> dict[str, int]:
        async with self.db.begin() as conn:
            daily = await conn.execute(delete(data_daily).where(data_daily.c.org_id == org_id))
            camps = await conn.execute(delete(data_campaigns).where(data_campaigns.c.org_id == org_id))
            clients = await conn.execute(delete(data_clients).where(data_clients.c.org_id == org_id))
            await conn.execute(delete(data_write_log).where(data_write_log.c.org_id == org_id))
        return {"clients": clients.rowcount, "campaigns": camps.rowcount, "daily_rows": daily.rowcount}


# --------------------------------------------------------------------------- the chat's product adapter


class StoreProductAPI:
    """Product tools answered from the organisation's own stored data (CHAT_PRODUCT_ADAPTER=store)."""

    def __init__(self, store: DataStore) -> None:
        self.store = store

    def _today(self, ctx: ToolContext) -> date:
        try:
            return datetime.now(ZoneInfo(ctx.org_timezone)).date()
        except Exception:  # noqa: BLE001 - unknown timezone name: fall back to UTC
            return datetime.now(UTC).date()

    async def call(self, ctx: ToolContext, tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
        org = ctx.org_id
        as_of = await self.store.data_as_of(org)
        if tool_name == "list_clients":
            rows = [{"client_id": c["client_id"], "name": c["name"]} for c in await self.store.list_clients(org)]
            return {"data_as_of": as_of, "rows": rows, **({} if rows else {"note": NO_DATA_NOTE})}
        if tool_name == "list_campaigns":
            rows = await self.store.list_campaigns(org, params.get("client_id"), params.get("status"))
            out = {"data_as_of": as_of, "currency": ctx.org_currency, "rows": rows}
            return out if rows or params else {**out, "note": NO_DATA_NOTE}
        if tool_name == "get_campaign_details":
            return {"data_as_of": as_of, "currency": ctx.org_currency, **(await self._campaign(org, params))}
        if tool_name == "get_campaign_performance":
            return await self._performance(ctx, params, as_of)
        if tool_name == "get_budget_pacing":
            return await self._pacing(ctx, params, as_of)
        if tool_name == "search_help_docs":
            return {"rows": _help(params.get("query", ""))}
        raise ToolInputError(f"unsupported tool {tool_name}")

    async def _campaign(self, org_id: uuid.UUID, params: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self.store.get_campaign(org_id, params["campaign_id"])
        except NotFound as exc:
            raise ToolInputError(f"campaign {params['campaign_id']!r} not found (use list_campaigns)") from exc

    async def _performance(self, ctx: ToolContext, params: dict[str, Any], as_of: str | None) -> dict[str, Any]:
        d_from, d_to = date.fromisoformat(params["date_from"]), date.fromisoformat(params["date_to"])
        if d_to < d_from:
            raise ToolInputError("date_to is before date_from")
        if (d_to - d_from).days > 731:
            raise ToolInputError("date range is longer than two years; use a shorter range")
        org = ctx.org_id
        c, d = data_campaigns.c, data_daily.c
        scope = select(c.campaign_id, c.name, c.platform).where(c.org_id == org)
        if params.get("campaign_id"):
            scope = scope.where(c.campaign_id == params["campaign_id"])
        elif params.get("client_id"):
            scope = scope.where(c.client_id == params["client_id"])
        else:
            raise ToolInputError("give campaign_id or client_id")
        breakdown = params.get("breakdown", "none")
        key_col = {"platform": c.platform, "day": d.day, "campaign": c.name}.get(breakdown)
        sums = [
            func.coalesce(func.sum(d.impressions), 0).label("impressions"),
            func.coalesce(func.sum(d.clicks), 0).label("clicks"),
            func.coalesce(func.sum(d.spend), 0).label("spend"),
            func.coalesce(func.sum(d.conversions), 0).label("conversions"),
            func.coalesce(func.sum(d.revenue), 0).label("revenue"),
        ]
        joined = data_daily.join(data_campaigns, and_(c.org_id == d.org_id, c.campaign_id == d.campaign_id))
        where = and_(d.org_id == org, d.day >= d_from, d.day <= d_to)
        if params.get("campaign_id"):
            where = and_(where, c.campaign_id == params["campaign_id"])
        else:
            where = and_(where, c.client_id == params["client_id"])
        async with self.store.db.connect() as conn:
            camps = (await conn.execute(scope.order_by(c.name))).all()
            if not camps:
                what = "campaign" if params.get("campaign_id") else "client's campaigns"
                raise ToolInputError(f"no {what} found for that ID (use list_clients / list_campaigns)")
            totals_row = (await conn.execute(select(*sums).select_from(joined).where(where))).one()
            groups = []
            if key_col is not None:
                order = key_col if breakdown == "day" else sums[2].desc()
                groups = (
                    await conn.execute(
                        select(key_col.label("k"), *sums)
                        .select_from(joined)
                        .where(where)
                        .group_by(key_col)
                        .order_by(order)
                    )
                ).all()
        totals = _derived(_floatify(totals_row._mapping))
        rows = [{breakdown: _f(g.k), **_derived(_floatify(g._mapping))} for g in groups]
        out = {
            "data_as_of": as_of,
            "currency": ctx.org_currency,
            "date_range": {"from": params["date_from"], "to": params["date_to"]},
            "scope": [x.name for x in camps],
            "totals": totals,
            "rows": rows[:MAX_BREAKDOWN_ROWS],
        }
        if len(rows) > MAX_BREAKDOWN_ROWS:
            out["rows_truncated"] = True
        if not totals_row.impressions and not totals_row.spend:
            out["note"] = "No results are stored for this date range."
        return out

    async def _pacing(self, ctx: ToolContext, params: dict[str, Any], as_of: str | None) -> dict[str, Any]:
        camp = await self._campaign(ctx.org_id, params)
        if camp["budget"] is None:
            raise ToolInputError("this campaign has no budget saved; it can be added in the Data tab")
        if not camp["flight_start"] or not camp["flight_end"]:
            raise ToolInputError("this campaign has no flight dates saved; they can be added in the Data tab")
        start, end = date.fromisoformat(camp["flight_start"]), date.fromisoformat(camp["flight_end"])
        last = min(self._today(ctx) - timedelta(days=1), end)
        spend = Decimal(0)
        if last >= start:
            async with self.store.db.connect() as conn:
                spend = await conn.scalar(
                    select(func.coalesce(func.sum(data_daily.c.spend), 0)).where(
                        and_(
                            data_daily.c.org_id == ctx.org_id,
                            data_daily.c.campaign_id == camp["campaign_id"],
                            data_daily.c.day >= start,
                            data_daily.c.day <= last,
                        )
                    )
                )
        return {
            "data_as_of": as_of,
            "currency": ctx.org_currency,
            "campaign_id": camp["campaign_id"],
            "name": camp["name"],
            "budget": camp["budget"],
            "spend_to_date": _f(round(Decimal(spend), 2)),
            "days_elapsed": max(0, (last - start).days + 1),
            "total_days": (end - start).days + 1,
        }

    async def write(
        self, ctx: ToolContext, tool_name: str, params: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        """A confirmed change from the chat, applied to the stored campaign. Retries with the same key return the
        first result without changing anything again."""
        org = ctx.org_id
        async with self.store.db.begin() as conn:
            prior = await conn.scalar(
                select(data_write_log.c.result).where(
                    and_(data_write_log.c.org_id == org, data_write_log.c.idempotency_key == idempotency_key)
                )
            )
            if prior is not None:
                return prior
            changes: dict[str, Any] = {}
            if tool_name == "update_campaign_budget":
                changes["budget"] = Decimal(str(params["new_budget"]))
            elif tool_name == "pause_campaign":
                changes["status"] = "paused"
            elif tool_name == "resume_campaign":
                changes["status"] = "active"
            elif tool_name == "rename_campaign":
                changes["name"] = str(params["new_name"])[:200]
            else:
                raise ToolInputError(f"unsupported write {tool_name}")
            res = await conn.execute(
                update(data_campaigns)
                .where(and_(data_campaigns.c.org_id == org, data_campaigns.c.campaign_id == params["campaign_id"]))
                .values(**changes, updated_at=func.now())
                .returning(*data_campaigns.c)
            )
            row = res.first()
            if row is None:
                raise ProductWriteConflict("campaign no longer exists")
            result = {"ok": True, "campaign": _campaign_json(row)}
            await conn.execute(
                data_write_log.insert().values(org_id=org, idempotency_key=idempotency_key, result=result)
            )
        return result


def _floatify(m: Any) -> dict[str, Any]:
    """Summed metrics as the plain numbers ``_derived`` expects (whole impressions/clicks, float money)."""
    out: dict[str, Any] = {}
    for k in ("impressions", "clicks", "spend", "conversions", "revenue"):
        v = Decimal(m[k])
        # Whole numbers stay whole (197 conversions, not 197.0), so answers quote them the way people write them.
        out[k] = int(v) if k in ("impressions", "clicks") or v == v.to_integral_value() else float(v)
    return out


_HELP = [
    (
        "Changing a campaign budget",
        "Campaigns → select campaign → Budget → Edit → Save. Or ask the assistant to change it and confirm the card.",
    ),
    (
        "Importing campaign results",
        "Data → Import a file → choose a .csv or .xlsx export (one row per campaign per "
        "day) → check the matched columns → Import.",
    ),
    ("Adding a client or campaign by hand", "Data → Clients & campaigns → Add client / Add campaign."),
    ("Correcting a day's figures", "Data → Clients & campaigns → open the campaign → Daily results → edit the day."),
]


def _help(query: str) -> list[dict[str, str]]:
    words = set(norm(query).split())
    scored = sorted(_HELP, key=lambda h: -len(words & set(norm(h[0] + " " + h[1]).split())))
    return [{"title": t, "steps": s} for t, s in scored[:2]]


__all__ = ["DataError", "DataStore", "ImportFileError", "NotFound", "StoreProductAPI"]
