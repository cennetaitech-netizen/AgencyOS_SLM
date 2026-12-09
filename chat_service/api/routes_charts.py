"""Charts and dashboards over the organisation's stored data (the Data tab).

Everyone in the org can run chart queries and open dashboards. Planners and org admins (the same roles that can edit
the data) can create, change and delete dashboards. A dashboard holds tile definitions only; the widget asks for each
tile's figures with ``POST /chat/data/query``, using the dashboard's date range and client filter.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from chat_service.api.routes_data import _errors
from chat_service.data.charts import ChartSpec, DashboardFilters, RangeSpec, Tile, org_today
from chat_service.principal import Principal


class QueryBody(BaseModel):
    chart: ChartSpec
    range: RangeSpec = Field(default_factory=RangeSpec)
    client_id: str | None = Field(default=None, max_length=64)  # a dashboard's client filter


class NewDashboard(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    starter: bool = False  # start with the standard tiles


class DashboardUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    filters: DashboardFilters | None = None
    tiles: list[Tile] | None = None


def register_chart_routes(app: FastAPI, services, principal, audited) -> None:
    async def editor(p: Principal = Depends(principal), svc=Depends(services)) -> Principal:
        s = svc.settings
        allowed = p.has_role(s.data_editor_role) or p.has_role(s.org_admin_role) or p.has_role(s.staff_role)
        if p.restricted or not allowed:  # dashboards are shared by the whole agency
            raise HTTPException(403, "your role can view dashboards but not change them")
        return p

    @app.post("/chat/data/query")
    @_errors
    async def chart_query(body: QueryBody, p: Principal = Depends(principal), svc=Depends(services)) -> dict[str, Any]:
        org = await svc.orgs.get(p.org_id)
        return await svc.charts.for_clients(p.client_ids).run(
            p.org_id,
            body.chart,
            body.range,
            currency=org.currency,
            today=org_today(org.timezone),
            client_filter=body.client_id,
        )

    @app.get("/chat/dashboards")
    async def dashboards(p: Principal = Depends(principal), svc=Depends(services)):
        s = svc.settings
        return {
            "dashboards": await svc.charts.for_clients(p.client_ids).list_dashboards(p.org_id),
            "can_edit": not p.restricted
            and (p.has_role(s.data_editor_role) or p.has_role(s.org_admin_role) or p.has_role(s.staff_role)),
        }

    @app.post("/chat/dashboards", status_code=201, dependencies=[audited("dashboard_created", "self")])
    @_errors
    async def create_dashboard(body: NewDashboard, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.charts.for_clients(p.client_ids).create_dashboard(p.org_id, p.user_id, body.name, body.starter)

    @app.get("/chat/dashboards/{dashboard_id}")
    @_errors
    async def get_dashboard(dashboard_id: uuid.UUID, p: Principal = Depends(principal), svc=Depends(services)):
        return await svc.charts.for_clients(p.client_ids).get_dashboard(p.org_id, dashboard_id)

    @app.patch("/chat/dashboards/{dashboard_id}", dependencies=[audited("dashboard_updated", "self")])
    @_errors
    async def update_dashboard(
        dashboard_id: uuid.UUID, body: DashboardUpdate, p: Principal = Depends(editor), svc=Depends(services)
    ):
        return await svc.charts.for_clients(p.client_ids).update_dashboard(
            p.org_id, dashboard_id, body.name, body.filters, body.tiles
        )

    @app.post(
        "/chat/dashboards/{dashboard_id}/tiles", status_code=201, dependencies=[audited("dashboard_tile_added", "self")]
    )
    @_errors
    async def add_tile(dashboard_id: uuid.UUID, body: ChartSpec, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.charts.for_clients(p.client_ids).add_tile(p.org_id, dashboard_id, body)

    @app.delete("/chat/dashboards/{dashboard_id}", status_code=204, dependencies=[audited("dashboard_deleted", "self")])
    @_errors
    async def delete_dashboard(dashboard_id: uuid.UUID, p: Principal = Depends(editor), svc=Depends(services)) -> None:
        await svc.charts.for_clients(p.client_ids).delete_dashboard(p.org_id, dashboard_id)
