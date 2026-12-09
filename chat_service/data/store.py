"""Each organisation's stored campaign data, and the product adapter that lets the chat read it.

``DataStore`` owns the data_* tables: manual entry, file imports (preview → commit) and sample data.
``StoreProductAPI`` answers the chat's product tools (list_clients, get_campaign_performance, …) from those tables,
with the same response shapes as the product API contract, so the engine, grounding check and evals don't change.
Every query is scoped to one org_id.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, cast, delete, func, literal_column, select, true, tuple_, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.data.fields import AGGREGATIONS, UNITS, WEIGHTS, Catalogue, FieldDef, header_norm
from chat_service.data.importer import (
    FIELDS,
    PLATFORMS,
    CheckResult,
    ImportFileError,
    Table,
    check,
    norm,
    slug_id,
)
from chat_service.data.levels import DIMENSIONS, dims_key, grain_label, label_of
from chat_service.db.schema import (
    data_campaigns,
    data_clients,
    data_daily,
    data_detail,
    data_fields,
    data_imports,
    data_write_log,
)
from chat_service.tools.product import MockProductAPI, ProductWriteConflict, _derived
from chat_service.tools.registry import ToolContext, ToolInputError

STATUSES = ("active", "paused", "ended")
MAX_BREAKDOWN_ROWS = 62
BATCH = 1000
MAX_FIELDS_PER_ORG = 2000
NO_DATA_NOTE = "No campaign data has been added for this organisation yet. An admin can import a file in the Data tab."
LIMITED_NOTE = (
    "This person can see only some of the agency's clients, and none of those has campaign data here. Other clients "
    "may exist; if they need one, their agency's admin can give them access on the Team page."
)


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
        self.clients: tuple[str, ...] | None = None  # set by for_clients: the only clients this view may read

    def for_clients(self, clients: tuple[str, ...] | None) -> DataStore:
        """A view of the store limited to some clients (a member their agency limited), or the store itself."""
        if clients is None:
            return self
        view = copy.copy(self)
        view.clients = tuple(clients)
        return view

    def _allowed(self, client_col: Any) -> Any:
        return client_col.in_(self.clients) if self.clients is not None else true()

    def _allowed_campaigns(self, org_id: uuid.UUID) -> Any:
        return select(data_campaigns.c.campaign_id).where(
            and_(data_campaigns.c.org_id == org_id, self._allowed(data_campaigns.c.client_id))
        )

    # ------------------------------------------------------------------ overview

    async def summary(self, org_id: uuid.UUID) -> dict[str, Any]:
        daily_scope = true() if self.clients is None else data_daily.c.campaign_id.in_(self._allowed_campaigns(org_id))
        async with self.db.connect() as conn:
            clients = await conn.scalar(
                select(func.count())
                .select_from(data_clients)
                .where(and_(data_clients.c.org_id == org_id, self._allowed(data_clients.c.client_id)))
            )
            camps = await conn.scalar(
                select(func.count())
                .select_from(data_campaigns)
                .where(and_(data_campaigns.c.org_id == org_id, self._allowed(data_campaigns.c.client_id)))
            )
            d = (
                await conn.execute(
                    select(
                        func.count(),
                        func.min(data_daily.c.day),
                        func.max(data_daily.c.day),
                        func.max(data_daily.c.updated_at),
                        func.coalesce(func.sum(data_daily.c.spend), 0),
                    ).where(and_(data_daily.c.org_id == org_id, daily_scope))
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
                .where(and_(data_clients.c.org_id == org_id, self._allowed(data_clients.c.client_id)))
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
            await conn.execute(
                delete(data_detail).where(and_(data_detail.c.org_id == org_id, data_detail.c.campaign_id.in_(camp_ids)))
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
        q = select(data_campaigns).where(
            and_(data_campaigns.c.org_id == org_id, self._allowed(data_campaigns.c.client_id))
        )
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
                        and_(
                            data_campaigns.c.org_id == org_id,
                            data_campaigns.c.campaign_id == campaign_id,
                            self._allowed(data_campaigns.c.client_id),
                        )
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
            await conn.execute(
                delete(data_detail).where(
                    and_(data_detail.c.org_id == org_id, data_detail.c.campaign_id == campaign_id)
                )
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
            stmt = pg_insert(data_daily).values(
                org_id=org_id, campaign_id=campaign_id, day=day, import_id=None, source="campaign", **vals
            )
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=["org_id", "campaign_id", "day"],
                    set_={**vals, "import_id": None, "source": "campaign", "updated_at": func.now()},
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
            # the day's finer rows (keywords, devices, …) go too, so breakdowns never show a day the totals don't
            await conn.execute(
                delete(data_detail).where(
                    and_(
                        data_detail.c.org_id == org_id,
                        data_detail.c.campaign_id == campaign_id,
                        data_detail.c.day == day,
                    )
                )
            )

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
        import_id = uuid.uuid4()
        async with self.db.begin() as conn:
            # a missing date/campaign/spend column shows in the report as 'blocking'
            result = check(table, catalogue=await self._catalogue(conn, org_id))
            report = result.report(await self._existing_campaign_keys(conn, org_id))
            await conn.execute(
                data_imports.insert().values(
                    id=import_id,
                    org_id=org_id,
                    user_id=user_id,
                    user_name=user_name[:120],
                    filename=filename[:255],
                    raw=table.to_json(),
                    mapping=result.saved_mapping(),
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
        if self.clients is not None:  # a file can hold any client's figures
            raise NotFound("import not found")
        async with self.db.connect() as conn:
            row = await self._load_import(conn, org_id, import_id)
        return {"import_id": str(row.id), "filename": row.filename, "status": row.status, **(row.summary or {})}

    async def remap_import(
        self,
        org_id: uuid.UUID,
        import_id: uuid.UUID,
        mapping: dict[str, str | None],
        skip_columns: list[str] | None = None,
        keep_columns: list[str] | None = None,
        breakdown_columns: list[str] | None = None,
        not_breakdown_columns: list[str] | None = None,
    ) -> dict[str, Any]:
        """Change which file column feeds the given fields (by header name; None = no column), choose extra columns
        not to keep (or to keep again), and re-check."""
        async with self.db.begin() as conn:
            row = await self._load_import(conn, org_id, import_id, for_update=True)
            if row.status != "preview":
                raise DataError("This import has already been completed.")
            table = Table.from_json(row.raw)
            idx = dict(row.mapping or {})  # only the fields given change; the rest keep their current column
            for fld, header in mapping.items():
                if fld not in FIELDS:
                    raise DataError(f"Unknown field {fld!r}.")
                if header in (None, ""):
                    idx[fld] = None
                elif header in table.header:
                    idx[fld] = table.header.index(header)
                else:
                    raise DataError(f"The file has no column called {header!r}.")
            skip = set(idx.get("_skip") or [])
            for header in skip_columns or []:
                if header not in table.header:
                    raise DataError(f"The file has no column called {header!r}.")
                skip.add(table.header.index(header))
            for header in keep_columns or []:
                if header in table.header:
                    skip.discard(table.header.index(header))
            idx["_skip"] = sorted(skip)
            on, off = set(idx.get("_dims") or []), set(idx.get("_not_dims") or [])
            for header in breakdown_columns or []:
                if header not in table.header:
                    raise DataError(f"The file has no column called {header!r}.")
                on.add(table.header.index(header))
                off.discard(table.header.index(header))
            for header in not_breakdown_columns or []:
                if header not in table.header:
                    raise DataError(f"The file has no column called {header!r}.")
                off.add(table.header.index(header))
                on.discard(table.header.index(header))
            idx["_dims"], idx["_not_dims"] = sorted(on), sorted(off)
            result = check(table, idx, await self._catalogue(conn, org_id))
            report = result.report(await self._existing_campaign_keys(conn, org_id))
            await conn.execute(
                update(data_imports)
                .where(data_imports.c.id == import_id)
                .values(mapping=result.saved_mapping(), summary=report)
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
            result: CheckResult = check(table, row.mapping, await self._catalogue(conn, org_id))
            if result.extra.get("blocking"):
                raise DataError(result.extra["blocking"])
            if "client" in result.missing and not (client_name or "").strip():
                raise DataError("The file has no client column: choose which client these campaigns belong to.")
            if "platform" in result.missing and not platform:
                raise DataError("The file has no platform column: choose the platform these campaigns ran on.")
            if not result.rows:
                raise DataError("There are no valid rows to import.")

            imported = await self._write_rows(conn, org_id, result, client_name, platform, import_id)
            outcome = {**(row.summary or {}), "imported": imported}
            await conn.execute(
                update(data_imports)
                .where(data_imports.c.id == import_id)
                .values(status="imported", committed_at=func.now(), raw=None, summary=outcome)
            )
        return {"import_id": str(import_id), "filename": row.filename, "status": "imported", **outcome}

    async def _write_rows(
        self,
        conn,
        org_id: uuid.UUID,
        result: CheckResult,
        client_name: str | None,
        platform: str | None,
        import_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Save checked rows: clients and campaigns created as needed, the field list updated, campaign-day figures
        upserted (core replaced, extra fields merged) and finer rows stored at their level. Used by file imports and
        by the platform connectors, so both follow the same rules."""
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
        field_platforms: dict[str, set[str]] = {}
        camp_of: dict[tuple, str] = {}  # (client, campaign ID, campaign name) in the file → stored campaign
        for r in result.rows:
            cname = (r.client_name or client_name or "").strip()
            cid = clients.get(norm(cname))
            if cid is None:
                cid = slug_id("cl", cname)
                await conn.execute(
                    pg_insert(data_clients).values(org_id=org_id, client_id=cid, name=cname).on_conflict_do_nothing()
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
            camp_of[(r.client_name, r.campaign_id, r.campaign_name)] = camp_id
            for k in r.extra:
                field_platforms.setdefault(k, set()).add(r.platform or platform or "other")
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
                    "extra": r.extra or None,
                    "import_id": import_id,
                    # a file with breakdowns gives campaign totals only where none were imported for that day
                    "source": "rollup" if result.dims else "campaign",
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
                if v["extra"]:
                    merged[k]["extra"] = {**(merged[k]["extra"] or {}), **v["extra"]}
            else:
                merged[k] = v
        values = list(merged.values())
        new_fields = await self._save_fields(conn, org_id, result, field_platforms)
        new_fields += await self._save_dimensions(conn, org_id, result, platform)
        detail_rows, kept_campaign_days = 0, 0
        if result.dims:
            detail_rows = await self._save_detail(conn, org_id, import_id, result, camp_of)
            kept_campaign_days = await conn.scalar(
                select(func.count())
                .select_from(data_daily)
                .where(
                    and_(
                        data_daily.c.org_id == org_id,
                        data_daily.c.source == "campaign",
                        tuple_(data_daily.c.campaign_id, data_daily.c.day).in_(
                            [(v["campaign_id"], v["day"]) for v in values]
                        ),
                    )
                )
            )
        # Core figures are replaced; extra fields are merged, so a second report for the same days (say,
        # impression share) adds its columns to the first instead of wiping them.
        empty = cast(literal_column("'{}'"), JSONB)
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
                        "extra": func.coalesce(data_daily.c.extra, empty).op("||")(
                            func.coalesce(stmt.excluded.extra, empty)
                        ),
                        "import_id": stmt.excluded.import_id,
                        "source": stmt.excluded.source,
                        "updated_at": func.now(),
                    },
                    # campaign totals from finer rows never replace figures imported at campaign level
                    where=(data_daily.c.source == "rollup") if result.dims else None,
                )
            )
        return {
            "daily_rows": len(values),
            "new_clients": new_clients,
            "new_campaigns": new_campaigns,
            "rows_rejected": result.rows_rejected,
            "extra_fields": len([k for k in result.filled if result.filled[k]]),
            "new_fields": new_fields,
            "level": grain_label(result.grain),
            "detail_rows": detail_rows,
            "campaign_days_kept": kept_campaign_days,
            "client_name": client_name if "client" in result.missing else None,
            "platform": platform if "platform" in result.missing else None,
        }

    async def save_table(
        self,
        org_id: uuid.UUID,
        table: Table,
        *,
        write_id: uuid.UUID,
        client_name: str | None = None,
        platform: str | None = None,
    ) -> dict[str, Any]:
        """Check and save rows that didn't come from an uploaded file (a platform connector's pull). Column names
        follow export headers, so the same matching, field types and breakdown rules apply."""
        async with self.db.begin() as conn:
            result = check(table, None, await self._catalogue(conn, org_id))
            if result.extra.get("blocking"):
                raise DataError(result.extra["blocking"])
            if not result.rows:
                return {"daily_rows": 0, "detail_rows": 0, "rows_rejected": result.rows_rejected, "warnings": []}
            out = await self._write_rows(conn, org_id, result, client_name, platform, write_id)
        return {**out, "warnings": result.warnings[:10], "errors": [e.to_json() for e in result.errors[:10]]}

    async def discard_import(self, org_id: uuid.UUID, import_id: uuid.UUID) -> None:
        async with self.db.begin() as conn:
            row = await self._load_import(conn, org_id, import_id, for_update=True)
            if row.status != "preview":
                raise DataError("This import has already been completed.")
            await conn.execute(
                update(data_imports).where(data_imports.c.id == import_id).values(status="discarded", raw=None)
            )

    async def list_imports(self, org_id: uuid.UUID, limit: int = 20) -> list[dict[str, Any]]:
        if self.clients is not None:  # a file can hold any client's figures
            return []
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

    # ------------------------------------------------------------------ the field catalogue

    async def _catalogue(self, conn, org_id: uuid.UUID) -> Catalogue:
        rows = (await conn.execute(select(data_fields).where(data_fields.c.org_id == org_id))).all()
        fields = [r for r in rows if not r.is_dimension]
        dims = [r for r in rows if r.is_dimension]
        return Catalogue(
            {r.field_key: FieldDef(r.field_key, r.label, r.unit, r.aggregation, r.weight) for r in fields},
            {header_norm(a): r.field_key for r in fields for a in (r.aliases or [])},
            {header_norm(a): r.field_key for r in dims for a in (r.aliases or [])},
        )

    async def _save_dimensions(self, conn, org_id: uuid.UUID, result: CheckResult, platform: str | None) -> int:
        """Record the file's breakdowns (ad group, keyword, device, …) in the field list. Returns how many are new."""
        if not result.dims:
            return 0
        existing = {
            r.field_key: r
            for r in await conn.execute(
                select(data_fields.c.field_key, data_fields.c.aliases, data_fields.c.platforms).where(
                    data_fields.c.org_id == org_id
                )
            )
        }
        plats = {d.platform or platform or "other" for d in result.detail}
        new = 0
        for i, key, _ in result.dims:
            header = str(result.header[i]).strip()[:200]
            old = existing.get(key)
            aliases = list(old.aliases) if old else []
            if header not in aliases:
                aliases.append(header)
            new += old is None
            stmt = pg_insert(data_fields).values(
                org_id=org_id,
                field_key=key,
                label=label_of(key) if key in DIMENSIONS else header,
                unit="text",
                aggregation="last",
                platforms=sorted(set(old.platforms if old else []) | plats),
                aliases=aliases[-20:],
                is_dimension=True,
            )
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=["org_id", "field_key"],
                    set_={
                        "aliases": stmt.excluded.aliases,
                        "platforms": stmt.excluded.platforms,
                        "is_dimension": True,
                        "updated_at": func.now(),
                    },
                )
            )
        return new

    async def _save_detail(
        self, conn, org_id: uuid.UUID, import_id: uuid.UUID, result: CheckResult, camp_of: dict[tuple, str]
    ) -> int:
        """Store the file's rows at their own level. Each campaign-day in the file replaces that campaign-day's rows of
        the same level, so a keyword that's gone from a re-imported report is gone from the data too."""
        rows: dict[tuple[str, Any, str], dict[str, Any]] = {}
        for d in result.detail:
            camp_id = camp_of[(d.client_name, d.campaign_id, d.campaign_name)]
            k = dims_key(d.dims)
            key = (camp_id, d.day, k)
            if key in rows:  # the same campaign reached by ID and by name
                for m in ("impressions", "clicks", "spend", "conversions", "revenue"):
                    rows[key][m] += getattr(d, m)
                continue
            rows[key] = {
                "org_id": org_id,
                "campaign_id": camp_id,
                "day": d.day,
                "grain": result.grain,
                "dims_key": k,
                "dims": d.dims,
                "impressions": d.impressions,
                "clicks": d.clicks,
                "spend": d.spend,
                "conversions": d.conversions,
                "revenue": d.revenue,
                "extra": d.extra or None,
                "import_id": import_id,
            }
        slices = sorted({(c, day) for c, day, _ in rows})
        for i in range(0, len(slices), BATCH):
            await conn.execute(
                delete(data_detail).where(
                    and_(
                        data_detail.c.org_id == org_id,
                        data_detail.c.grain == result.grain,
                        tuple_(data_detail.c.campaign_id, data_detail.c.day).in_(slices[i : i + BATCH]),
                    )
                )
            )
        values = list(rows.values())
        for i in range(0, len(values), BATCH):
            await conn.execute(data_detail.insert().values(values[i : i + BATCH]))
        return len(values)

    async def _save_fields(self, conn, org_id: uuid.UUID, result: CheckResult, platforms: dict[str, set[str]]) -> int:
        """Add the file's extra fields to the catalogue (new ones with their worked-out type and rule; known ones
        gain this file's header and platforms). Returns how many are new."""
        kept = [(i, fd) for i, fd, _ in result.extras if result.filled.get(fd.key)]
        if not kept:
            return 0
        existing = {
            r.field_key: r
            for r in await conn.execute(
                select(data_fields.c.field_key, data_fields.c.aliases, data_fields.c.platforms).where(
                    data_fields.c.org_id == org_id
                )
            )
        }
        new = [fd.key for _, fd in kept if fd.key not in existing]
        if len(existing) + len(new) > MAX_FIELDS_PER_ORG:
            raise DataError(
                f"This file would take your organisation past {MAX_FIELDS_PER_ORG} fields. "
                "Choose columns not to keep in the preview."
            )
        for i, fd in kept:
            header = str(result.header[i]).strip()[:200]
            old = existing.get(fd.key)
            aliases = list(old.aliases) if old else []
            if header not in aliases:
                aliases.append(header)
            plats = sorted(set(old.platforms if old else []) | platforms.get(fd.key, set()))
            stmt = pg_insert(data_fields).values(
                org_id=org_id,
                field_key=fd.key,
                label=fd.label,
                unit=fd.unit,
                aggregation=fd.aggregation,
                weight=fd.weight,
                platforms=plats,
                aliases=aliases[-20:],
            )
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=["org_id", "field_key"],
                    set_={
                        "aliases": stmt.excluded.aliases,
                        "platforms": stmt.excluded.platforms,
                        "updated_at": func.now(),
                    },
                )
            )
        return len(new)

    @staticmethod
    def _field_json(r: Any) -> dict[str, Any]:
        fd = FieldDef(r.field_key, r.label, r.unit, r.aggregation, r.weight)
        return {
            "key": r.field_key,
            "label": r.label,
            "unit": r.unit,
            "aggregation": r.aggregation,
            "weight": r.weight,
            "how": "a breakdown: rows are split by it" if r.is_dimension else fd.how(),
            "platforms": r.platforms,
            "aliases": r.aliases,
            "description": r.description,
            "hidden": r.hidden,
            "is_dimension": r.is_dimension,
            "core": False,
            "updated_at": _f(r.updated_at),
        }

    async def list_fields(self, org_id: uuid.UUID, include_hidden: bool = True) -> list[dict[str, Any]]:
        q = select(data_fields).where(data_fields.c.org_id == org_id).order_by(data_fields.c.label)
        if not include_hidden:
            q = q.where(data_fields.c.hidden.is_(False))
        async with self.db.connect() as conn:
            return [self._field_json(r) for r in await conn.execute(q)]

    async def get_field(self, org_id: uuid.UUID, key: str) -> dict[str, Any]:
        async with self.db.connect() as conn:
            r = (
                await conn.execute(
                    select(data_fields).where(and_(data_fields.c.org_id == org_id, data_fields.c.field_key == key))
                )
            ).first()
        if r is None:
            raise NotFound(f"field {key!r} not found")
        return self._field_json(r)

    async def update_field(self, org_id: uuid.UUID, key: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Correct a field's label, type, rule, description or visibility. Text stays text and numbers stay numbers
        (the stored values were read as that type)."""
        cur = await self.get_field(org_id, key)
        values: dict[str, Any] = {}
        unit = changes.get("unit", cur["unit"])
        if unit not in UNITS:
            raise DataError("Choose a type from the list.")
        if (unit == "text") != (cur["unit"] == "text"):
            raise DataError("A text field stays text and a number field stays a number; the values were read that way.")
        agg = changes.get("aggregation", cur["aggregation"])
        if agg not in AGGREGATIONS:
            raise DataError("Choose how the field adds up from the list.")
        if unit == "text" and agg not in ("last", "none"):
            raise DataError("A text field can only show its latest value.")
        weight = changes.get("weight", cur["weight"])
        if agg == "weighted_avg":
            weight = weight or "impressions"
            if weight not in WEIGHTS:
                raise DataError("Weight it by impressions, clicks, conversions or spend.")
        else:
            weight = None
        values.update(unit=unit, aggregation=agg, weight=weight)
        if changes.get("label") is not None:
            label = str(changes["label"]).strip()
            if not label:
                raise DataError("The name can't be empty.")
            values["label"] = label[:200]
        if "description" in changes:
            values["description"] = str(changes["description"] or "").strip()[:1000] or None
        if changes.get("hidden") is not None:
            values["hidden"] = bool(changes["hidden"])
        async with self.db.begin() as conn:
            r = (
                await conn.execute(
                    update(data_fields)
                    .where(and_(data_fields.c.org_id == org_id, data_fields.c.field_key == key))
                    .values(**values, updated_at=func.now())
                    .returning(*data_fields.c)
                )
            ).one()
        return self._field_json(r)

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
            await conn.execute(delete(data_detail).where(data_detail.c.org_id == org_id))
            camps = await conn.execute(delete(data_campaigns).where(data_campaigns.c.org_id == org_id))
            clients = await conn.execute(delete(data_clients).where(data_clients.c.org_id == org_id))
            await conn.execute(delete(data_write_log).where(data_write_log.c.org_id == org_id))
            await conn.execute(delete(data_fields).where(data_fields.c.org_id == org_id))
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
        store = self.store.for_clients(ctx.client_ids)  # a member limited to some clients sees only those
        as_of = await self.store.data_as_of(org)
        if tool_name == "list_clients":
            rows = [{"client_id": c["client_id"], "name": c["name"]} for c in await store.list_clients(org)]
            empty_note = LIMITED_NOTE if ctx.client_ids is not None else NO_DATA_NOTE
            return {"data_as_of": as_of, "rows": rows, **({} if rows else {"note": empty_note})}
        if tool_name == "list_campaigns":
            rows = await store.list_campaigns(org, params.get("client_id"), params.get("status"))
            out = {"data_as_of": as_of, "currency": ctx.org_currency, "rows": rows}
            return (
                out if rows or params else {**out, "note": LIMITED_NOTE if ctx.client_ids is not None else NO_DATA_NOTE}
            )
        if tool_name == "get_campaign_details":
            return {"data_as_of": as_of, "currency": ctx.org_currency, **(await self._campaign(store, org, params))}
        if tool_name == "get_campaign_performance":
            return await self._performance(ctx, params, as_of)
        if tool_name == "get_budget_pacing":
            return await self._pacing(ctx, params, as_of)
        if tool_name == "search_help_docs":
            return {"rows": _help(params.get("query", ""))}
        raise ToolInputError(f"unsupported tool {tool_name}")

    async def _campaign(self, store: DataStore, org_id: uuid.UUID, params: dict[str, Any]) -> dict[str, Any]:
        try:
            return await store.get_campaign(org_id, params["campaign_id"])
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
        if ctx.client_ids is not None:  # a member limited to some clients: others look like they don't exist
            scope = scope.where(c.client_id.in_(ctx.client_ids))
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
        if ctx.client_ids is not None:
            where = and_(where, c.client_id.in_(ctx.client_ids))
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
        camp = await self._campaign(self.store.for_clients(ctx.client_ids), ctx.org_id, params)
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
            allowed = data_campaigns.c.client_id.in_(ctx.client_ids) if ctx.client_ids is not None else true()
            res = await conn.execute(
                update(data_campaigns)
                .where(
                    and_(
                        data_campaigns.c.org_id == org,
                        data_campaigns.c.campaign_id == params["campaign_id"],
                        allowed,
                    )
                )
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
