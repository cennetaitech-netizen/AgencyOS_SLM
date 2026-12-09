"""Ad platform connections: connect (OAuth), choose accounts and levels, sync now, see runs, disconnect.

Planners and admins who see every client manage connections; a member limited to some clients sees none (a
connection's accounts can belong to any client). The platform sends the browser back to ``/chat/connectors/callback``
with a one-time state, which alone says whose organisation the new connection belongs to.
"""

from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from chat_service.api.routes_data import _errors
from chat_service.data.store import DataError
from chat_service.principal import Principal


class AccountChoice(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    client_name: str = Field(min_length=1, max_length=200)


class ConnectionUpdate(BaseModel):
    accounts: list[AccountChoice] | None = Field(default=None, max_length=50)
    levels: list[str] | None = Field(default=None, max_length=20)
    history_days: int | None = Field(default=None, ge=1, le=1200)
    conversion_action: str | None = Field(default=None, max_length=100)
    paused: bool | None = None


def register_connector_routes(app: FastAPI, services, principal, audited) -> None:
    def can_manage(p: Principal, svc) -> bool:
        s = svc.settings
        if p.restricted:
            return False
        return p.has_role(s.data_editor_role) or p.has_role(s.org_admin_role) or p.has_role(s.staff_role)

    async def manager(p: Principal = Depends(principal), svc=Depends(services)) -> Principal:
        if not can_manage(p, svc):
            raise HTTPException(403, "only planners and admins can manage platform connections")
        return p

    def base_url(request: Request, svc) -> str:
        return (svc.settings.public_base_url or str(request.base_url)).rstrip("/")

    def callback_url(request: Request, svc) -> str:
        return f"{base_url(request, svc)}/chat/connectors/callback"

    @app.get("/chat/connectors")
    async def connectors(p: Principal = Depends(principal), svc=Depends(services)) -> dict[str, Any]:
        manage = can_manage(p, svc)
        return {
            "platforms": svc.connectors.platforms(),
            "connections": await svc.connectors.list(p.org_id) if manage else [],
            "can_manage": manage,
        }

    @app.post("/chat/connectors/{platform}/start", dependencies=[audited("connector_started", "self")])
    @_errors
    async def start(platform: str, request: Request, p: Principal = Depends(manager), svc=Depends(services)):
        url = await svc.connectors.start(p.org_id, p.user_id, platform, callback_url(request, svc))
        return {"authorize_url": url}

    @app.get("/chat/connectors/callback", include_in_schema=False)
    async def callback(
        request: Request,
        state: str = Query(default="", max_length=200),
        code: str | None = Query(default=None, max_length=4000),
        error: str | None = Query(default=None, max_length=500),
        error_description: str | None = Query(default=None, max_length=500),
        svc=Depends(services),
    ) -> RedirectResponse:
        """Where the platform sends the browser back. Lands on the Data tab either way."""
        home = base_url(request, svc)
        try:
            done = await svc.connectors.finish(state, code, error_description or error)
        except DataError as exc:
            return RedirectResponse(f"{home}/?{urlencode({'connection_error': str(exc)})}", status_code=303)
        except Exception:  # noqa: BLE001 - a platform failure shows as a message, never a stack trace
            msg = "The platform sign-in didn't complete. Try connecting again."
            return RedirectResponse(f"{home}/?{urlencode({'connection_error': msg})}", status_code=303)
        return RedirectResponse(f"{home}/?{urlencode({'connection': done['connection_id']})}", status_code=303)

    @app.get("/chat/connectors/sample/authorize", include_in_schema=False)
    async def sample_authorize(
        request: Request,
        state: str = Query(max_length=200),
        redirect_uri: str = Query(max_length=500),
        svc=Depends(services),
    ) -> RedirectResponse:
        """The pretend platform's sign-in page: sends the browser straight back with a code."""
        if "sample" not in svc.connectors.connectors:
            raise HTTPException(404)
        if redirect_uri != callback_url(request, svc):  # never an open redirect
            raise HTTPException(400, "unexpected redirect address")
        return RedirectResponse(f"{redirect_uri}?{urlencode({'state': state, 'code': 'sample'})}", status_code=303)

    @app.get("/chat/connectors/{connection_id}")
    @_errors
    async def get_connection(connection_id: uuid.UUID, p: Principal = Depends(manager), svc=Depends(services)):
        return await svc.connectors.get(p.org_id, connection_id)

    @app.get("/chat/connectors/{connection_id}/accounts")
    @_errors
    async def accounts(connection_id: uuid.UUID, p: Principal = Depends(manager), svc=Depends(services)):
        return {"accounts": await svc.connectors.discover_accounts(p.org_id, connection_id)}

    @app.patch("/chat/connectors/{connection_id}", dependencies=[audited("connector_updated", "self")])
    @_errors
    async def update_connection(
        connection_id: uuid.UUID, body: ConnectionUpdate, p: Principal = Depends(manager), svc=Depends(services)
    ):
        out = await svc.connectors.configure(
            p.org_id,
            connection_id,
            [a.model_dump() for a in body.accounts] if body.accounts is not None else None,
            body.levels,
            body.history_days,
            body.conversion_action,
            body.paused,
        )
        if out["sync_requested"]:
            svc.connectors.kick(connection_id, "first")
        return out

    @app.post("/chat/connectors/{connection_id}/sync", dependencies=[audited("connector_sync_requested", "self")])
    @_errors
    async def sync_now(connection_id: uuid.UUID, p: Principal = Depends(manager), svc=Depends(services)):
        out = await svc.connectors.request_sync(p.org_id, connection_id)
        svc.connectors.kick(connection_id, "manual")
        return out

    @app.get("/chat/connectors/{connection_id}/runs")
    @_errors
    async def runs(connection_id: uuid.UUID, p: Principal = Depends(manager), svc=Depends(services)):
        return {"runs": await svc.connectors.runs(p.org_id, connection_id)}

    @app.delete(
        "/chat/connectors/{connection_id}", status_code=204, dependencies=[audited("connector_removed", "self")]
    )
    @_errors
    async def disconnect(connection_id: uuid.UUID, p: Principal = Depends(manager), svc=Depends(services)) -> None:
        await svc.connectors.disconnect(p.org_id, connection_id)
