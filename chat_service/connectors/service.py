"""Connections to ad platforms: signing in, choosing accounts, and pulling figures on a schedule.

A sync pulls every chosen account and level for a date window and saves it through the same path as a file import
(``DataStore.save_table``). The first sync loads ``history_days`` of the past; later ones pull from a little before the
last day already pulled (the platform's ``repull_days``), because platforms revise recent days. Campaign level is
pulled before finer levels, so campaign figures always come from the platform's own campaign report.

A connection is claimed while it syncs (``claimed_at``), so the scheduled job and a "Sync now" never run it twice.
Sign-in tokens are stored encrypted and never leave the server.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from chat_service.config import Settings
from chat_service.connectors.base import Account, AuthExpired, Connector, ConnectorError, date_chunks, pkce_pair
from chat_service.crypto import FieldCipher
from chat_service.data.store import DataError, DataStore, NotFound
from chat_service.db.schema import data_connect_states, data_connections, data_sync_runs

log = logging.getLogger("chat_service.connectors")
STATE_MINUTES = 15
CLAIM_MINUTES = 60
MAX_ACCOUNTS = 50


def build_connectors(settings: Settings, http=None, backoff_seconds: float = 2.0) -> dict[str, Connector]:
    from chat_service.connectors.google_ads import GoogleAds
    from chat_service.connectors.meta import Meta
    from chat_service.connectors.sample import Sample

    kw = {"http": http, "backoff_seconds": backoff_seconds}
    out: dict[str, Connector] = {
        "google_ads": GoogleAds(
            settings.google_ads_client_id,
            settings.google_ads_client_secret,
            settings.google_ads_login_customer_id,
            **kw,
        ),
        "meta": Meta(settings.meta_app_id, settings.meta_app_secret, **kw),
    }
    if settings.sample_connector:
        out["sample"] = Sample(**kw)
    return out


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, date | datetime) else v


class ConnectorService:
    def __init__(
        self,
        db: AsyncEngine,
        settings: Settings,
        data: DataStore,
        cipher: FieldCipher,
        connectors: dict[str, Connector] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.data = data
        self.cipher = cipher
        self.connectors = connectors if connectors is not None else build_connectors(settings)
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ platforms and sign-in

    def platforms(self) -> list[dict[str, Any]]:
        return [
            {
                "platform": c.platform,
                "label": c.label,
                "configured": c.configured,
                "note": c.note,
                "levels": [{"key": lv.key, "label": lv.label, "default": lv.default} for lv in c.levels],
            }
            for c in self.connectors.values()
        ]

    def connector(self, platform: str) -> Connector:
        c = self.connectors.get(platform)
        if c is None:
            raise NotFound(f"no platform {platform!r}")
        return c

    async def start(self, org_id: uuid.UUID, user_id: uuid.UUID, platform: str, redirect_uri: str) -> str:
        """The platform's sign-in address, with a one-time state that brings the person back to this organisation."""
        c = self.connector(platform)
        if not c.configured:
            raise DataError(f"{c.label} isn't set up on this server yet. AgencyOS staff need to add its app keys.")
        state = secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair() if c.uses_pkce else (None, None)
        async with self.db.begin() as conn:
            await conn.execute(
                delete(data_connect_states).where(
                    data_connect_states.c.created_at < func.now() - timedelta(minutes=STATE_MINUTES)
                )
            )
            await conn.execute(
                data_connect_states.insert().values(
                    state=state,
                    org_id=org_id,
                    user_id=user_id,
                    platform=platform,
                    verifier=verifier,
                    redirect_uri=redirect_uri,
                )
            )
        return c.authorize_url(state, redirect_uri, challenge)

    async def finish(self, state: str, code: str | None, error: str | None) -> dict[str, Any]:
        """The platform sent the browser back: turn the code into a saved, encrypted sign-in. The one-time state
        (not the browser's own sign-in) says whose organisation it is for."""
        async with self.db.begin() as conn:
            row = (
                await conn.execute(
                    delete(data_connect_states)
                    .where(data_connect_states.c.state == state)
                    .returning(*data_connect_states.c)
                )
            ).first()
        if row is None or row.created_at < datetime.now(UTC) - timedelta(minutes=STATE_MINUTES):
            raise DataError("This connection attempt has expired. Start it again from the Data tab.")
        if error or not code:
            raise DataError(f"The platform didn't connect: {error or 'no code came back'}.")
        c = self.connector(row.platform)
        creds, name = await c.exchange(code, row.redirect_uri, row.verifier)
        connection_id = uuid.uuid4()
        defaults = [lv.key for lv in c.levels if lv.default]
        async with self.db.begin() as conn:
            await conn.execute(
                data_connections.insert().values(
                    connection_id=connection_id,
                    org_id=row.org_id,
                    platform=row.platform,
                    name=str(name)[:200],
                    status="setup",
                    credentials=self.cipher.encrypt_json(creds),
                    accounts=[],
                    settings={"levels": defaults, "history_days": self.settings.connector_history_days},
                    created_by=row.user_id,
                )
            )
        return {"connection_id": str(connection_id), "org_id": str(row.org_id), "platform": row.platform}

    # ------------------------------------------------------------------ connections

    def _json(self, r: Any, last_run: dict[str, Any] | None = None) -> dict[str, Any]:
        c = self.connectors.get(r.platform)
        return {
            "connection_id": str(r.connection_id),
            "platform": r.platform,
            "platform_label": c.label if c else r.platform,
            "name": r.name,
            "status": r.status,
            "accounts": r.accounts,
            "settings": r.settings,
            "last_sync_at": _iso(r.last_sync_at),
            "last_success_at": _iso(r.last_success_at),
            "synced_through": _iso(r.synced_through),
            "last_error": r.last_error,
            "sync_requested": r.sync_requested,
            "created_at": _iso(r.created_at),
            "last_run": last_run,
        }

    async def _row(self, conn, org_id: uuid.UUID, connection_id: uuid.UUID) -> Any:
        r = (
            await conn.execute(
                select(data_connections).where(
                    and_(data_connections.c.org_id == org_id, data_connections.c.connection_id == connection_id)
                )
            )
        ).first()
        if r is None:
            raise NotFound("connection not found")
        return r

    async def list(self, org_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            rows = (
                await conn.execute(
                    select(data_connections)
                    .where(data_connections.c.org_id == org_id)
                    .order_by(data_connections.c.created_at)
                )
            ).all()
            out = []
            for r in rows:
                last = (
                    await conn.execute(
                        select(data_sync_runs)
                        .where(data_sync_runs.c.connection_id == r.connection_id)
                        .order_by(data_sync_runs.c.started_at.desc())
                        .limit(1)
                    )
                ).first()
                out.append(self._json(r, self._run_json(last) if last else None))
        return out

    async def get(self, org_id: uuid.UUID, connection_id: uuid.UUID) -> dict[str, Any]:
        async with self.db.connect() as conn:
            return self._json(await self._row(conn, org_id, connection_id))

    async def discover_accounts(self, org_id: uuid.UUID, connection_id: uuid.UUID) -> list[dict[str, Any]]:
        """The ad accounts this sign-in can see, asked of the platform now."""
        async with self.db.connect() as conn:
            r = await self._row(conn, org_id, connection_id)
        try:
            accounts = await self.connector(r.platform).accounts(self.cipher.decrypt_json(r.credentials) or {})
        except AuthExpired as exc:
            await self._set(connection_id, status="reconnect", last_error=str(exc))
            raise DataError(str(exc)) from exc
        except ConnectorError as exc:
            raise DataError(str(exc)) from exc
        return [a.to_json() for a in accounts]

    async def configure(
        self,
        org_id: uuid.UUID,
        connection_id: uuid.UUID,
        accounts: list[dict[str, Any]] | None = None,
        levels: list[str] | None = None,
        history_days: int | None = None,
        conversion_action: str | None = None,
        paused: bool | None = None,
    ) -> dict[str, Any]:
        """Choose accounts (each with the client its figures belong to), levels and how far back to start."""
        async with self.db.begin() as conn:
            r = await self._row(conn, org_id, connection_id)
            c = self.connector(r.platform)
            values: dict[str, Any] = {"updated_at": func.now()}
            settings = dict(r.settings or {})
            if accounts is not None:
                if len(accounts) > MAX_ACCOUNTS:
                    raise DataError(f"Choose up to {MAX_ACCOUNTS} accounts per connection.")
                known = {a.id: a for a in await c.accounts(self.cipher.decrypt_json(r.credentials) or {})}
                chosen = []
                for a in accounts:
                    acc = known.get(str(a.get("id")))
                    if acc is None:
                        raise DataError(f"This sign-in can't see the account {a.get('id')!r}.")
                    client = str(a.get("client_name") or "").strip()
                    if not client:
                        raise DataError(f"Say which client the account {acc.name!r} belongs to.")
                    chosen.append({**acc.to_json(), "client_name": client[:200]})
                values["accounts"] = chosen
            if levels is not None:
                valid = {lv.key for lv in c.levels}
                bad = [lv for lv in levels if lv not in valid]
                if bad:
                    raise DataError(f"{c.label} has no level {bad[0]!r}.")
                settings["levels"] = ["campaign", *[lv for lv in levels if lv != "campaign"]]
            if history_days is not None:
                settings["history_days"] = max(1, min(int(history_days), c.max_history_days))
            if conversion_action is not None:
                settings["conversion_action"] = conversion_action.strip()[:100] or None
            values["settings"] = settings
            if paused is not None:
                values["status"] = "paused" if paused else "active"
            chosen_accounts = values.get("accounts", r.accounts)
            if r.status == "setup" and chosen_accounts:
                values["status"] = "active"
                values["sync_requested"] = True  # the first pull starts straight away
            await conn.execute(
                update(data_connections).where(data_connections.c.connection_id == connection_id).values(**values)
            )
        return await self.get(org_id, connection_id)

    async def request_sync(self, org_id: uuid.UUID, connection_id: uuid.UUID) -> dict[str, Any]:
        async with self.db.begin() as conn:
            r = await self._row(conn, org_id, connection_id)
            if not r.accounts:
                raise DataError("Choose at least one account first.")
            if r.status in ("reconnect", "paused"):
                raise DataError("Connect it again first." if r.status == "reconnect" else "This connection is paused.")
            await conn.execute(
                update(data_connections)
                .where(data_connections.c.connection_id == connection_id)
                .values(sync_requested=True)
            )
        return await self.get(org_id, connection_id)

    async def disconnect(self, org_id: uuid.UUID, connection_id: uuid.UUID) -> None:
        """Forget the sign-in and stop syncing. Figures already pulled stay in the organisation's data."""
        async with self.db.begin() as conn:
            await self._row(conn, org_id, connection_id)
            await conn.execute(delete(data_connections).where(data_connections.c.connection_id == connection_id))

    def _run_json(self, r: Any) -> dict[str, Any]:
        return {
            "run_id": str(r.run_id),
            "kind": r.kind,
            "status": r.status,
            "date_from": _iso(r.date_from),
            "date_to": _iso(r.date_to),
            "summary": r.summary,
            "error": r.error,
            "started_at": _iso(r.started_at),
            "finished_at": _iso(r.finished_at),
        }

    async def runs(self, org_id: uuid.UUID, connection_id: uuid.UUID, limit: int = 20) -> list[dict[str, Any]]:
        async with self.db.connect() as conn:
            await self._row(conn, org_id, connection_id)
            rows = await conn.execute(
                select(data_sync_runs)
                .where(data_sync_runs.c.connection_id == connection_id)
                .order_by(data_sync_runs.c.started_at.desc())
                .limit(limit)
            )
            return [self._run_json(r) for r in rows]

    # ------------------------------------------------------------------ syncing

    async def _set(self, connection_id: uuid.UUID, **values: Any) -> None:
        async with self.db.begin() as conn:
            await conn.execute(
                update(data_connections)
                .where(data_connections.c.connection_id == connection_id)
                .values(**values, updated_at=func.now())
            )

    async def _claim(self, connection_id: uuid.UUID) -> Any:
        stale = func.now() - timedelta(minutes=CLAIM_MINUTES)
        async with self.db.begin() as conn:
            return (
                await conn.execute(
                    update(data_connections)
                    .where(
                        and_(
                            data_connections.c.connection_id == connection_id,
                            data_connections.c.status.in_(("active", "error", "syncing")),
                            or_(data_connections.c.claimed_at.is_(None), data_connections.c.claimed_at < stale),
                        )
                    )
                    .values(claimed_at=func.now(), status="syncing", sync_requested=False)
                    .returning(*data_connections.c)
                )
            ).first()

    def window(self, r: Any, c: Connector, account: Account, today: date | None = None) -> tuple[date, date]:
        """From before the last day pulled (platforms revise recent days) — or, the first time, ``history_days``
        back — up to today in the account's own time zone."""
        try:
            end = today or datetime.now(ZoneInfo(account.timezone or "UTC")).date()
        except Exception:  # noqa: BLE001 - an unknown zone name: fall back to UTC
            end = today or datetime.now(UTC).date()
        history = int((r.settings or {}).get("history_days") or self.settings.connector_history_days)
        if r.synced_through:
            start = min(r.synced_through, end) - timedelta(days=c.repull_days)
        else:
            start = end - timedelta(days=history - 1)
        return max(start, end - timedelta(days=c.max_history_days)), end

    async def sync(
        self, connection_id: uuid.UUID, kind: str = "scheduled", today: date | None = None
    ) -> dict[str, Any]:
        """Pull every chosen account and level. Returns the run; a connection already syncing is left alone."""
        r = await self._claim(connection_id)
        if r is None:
            return {"status": "skipped"}
        c = self.connector(r.platform)
        run_id = uuid.uuid4()
        kind = "first" if r.synced_through is None else kind
        async with self.db.begin() as conn:
            await conn.execute(
                data_sync_runs.insert().values(
                    run_id=run_id, connection_id=connection_id, org_id=r.org_id, kind=kind, status="running"
                )
            )
        summary: dict[str, Any] = {}
        d_min: date | None = None
        d_max: date | None = None
        try:
            creds = self.cipher.decrypt_json(r.credentials) or {}
            levels = (r.settings or {}).get("levels") or ["campaign"]
            levels = ["campaign", *[lv for lv in levels if lv != "campaign"]]  # campaign figures first
            for a in r.accounts:
                account = Account(a["id"], a.get("name") or a["id"], a.get("currency"), a.get("timezone"))
                start, end = self.window(r, c, account, today)
                d_min = min(d_min or start, start)
                d_max = max(d_max or end, end)
                per_level: dict[str, Any] = {}
                for level in levels:
                    rows_saved = detail_saved = rejected = 0
                    for chunk_from, chunk_to in date_chunks(start, end, c.chunk_days):
                        rows = await c.fetch(creds, account, level, chunk_from, chunk_to, r.settings or {})
                        if not rows:
                            continue
                        for row in rows:
                            row["Client"] = a["client_name"]
                        out = await self.data.save_table(r.org_id, c.table(rows, level), write_id=run_id)
                        rows_saved += out.get("daily_rows", 0)
                        detail_saved += out.get("detail_rows", 0)
                        rejected += out.get("rows_rejected", 0)
                    per_level[level] = {"campaign_days": rows_saved, "detail_rows": detail_saved, "rejected": rejected}
                summary[a["id"]] = {"name": account.name, "from": start.isoformat(), "to": end.isoformat(), **per_level}
        except AuthExpired as exc:
            await self._finish(run_id, connection_id, "error", summary, str(exc), d_min, d_max, status="reconnect")
            return {"status": "error", "error": str(exc), "run_id": str(run_id)}
        except (ConnectorError, DataError) as exc:
            await self._finish(run_id, connection_id, "error", summary, str(exc), d_min, d_max, status="error")
            return {"status": "error", "error": str(exc), "run_id": str(run_id)}
        except Exception as exc:  # noqa: BLE001 - record any failure on the connection instead of losing it
            log.exception("sync failed for connection %s", connection_id)
            msg = f"The sync failed unexpectedly ({type(exc).__name__}). It will be tried again."
            await self._finish(run_id, connection_id, "error", summary, msg, d_min, d_max, status="error")
            return {"status": "error", "error": msg, "run_id": str(run_id)}
        await self._finish(run_id, connection_id, "ok", summary, None, d_min, d_max, status="active", through=d_max)
        return {"status": "ok", "run_id": str(run_id), "summary": summary}

    async def _finish(self, run_id, connection_id, run_status, summary, error, d_from, d_to, *, status, through=None):
        async with self.db.begin() as conn:
            await conn.execute(
                update(data_sync_runs)
                .where(data_sync_runs.c.run_id == run_id)
                .values(
                    status=run_status,
                    summary=summary,
                    error=error,
                    date_from=d_from,
                    date_to=d_to,
                    finished_at=func.now(),
                )
            )
            values: dict[str, Any] = {
                "status": status,
                "claimed_at": None,
                "last_sync_at": func.now(),
                "last_error": error,
                "updated_at": func.now(),
            }
            if run_status == "ok":
                values["last_success_at"] = func.now()
                values["synced_through"] = through
            await conn.execute(
                update(data_connections).where(data_connections.c.connection_id == connection_id).values(**values)
            )

    def kick(self, connection_id: uuid.UUID, kind: str = "manual") -> None:
        """Start a sync in the background of this process (the scheduled job also picks up requested syncs)."""
        task = asyncio.create_task(self.sync(connection_id, kind))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run_due(self) -> int:
        """Sync every connection that asked to, or hasn't synced for ``connector_sync_hours``. Returns how many ran."""
        due_before = func.now() - timedelta(hours=self.settings.connector_sync_hours)
        async with self.db.connect() as conn:
            ids = (
                (
                    await conn.execute(
                        select(data_connections.c.connection_id).where(
                            and_(
                                data_connections.c.status.in_(("active", "error")),
                                or_(
                                    data_connections.c.sync_requested.is_(True),
                                    data_connections.c.last_sync_at.is_(None),
                                    data_connections.c.last_sync_at < due_before,
                                ),
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )
        ran = 0
        for cid in ids:
            if (await self.sync(cid, "scheduled")).get("status") != "skipped":
                ran += 1
        return ran


__all__ = ["ConnectorService", "build_connectors"]
