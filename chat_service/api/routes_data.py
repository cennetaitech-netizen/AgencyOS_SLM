"""Each organisation's own campaign data: summary, clients, campaigns, daily results, file imports, sample data.

Everyone in the org can read it. Planners and org admins (``data_editor_role``/``org_admin_role``) can add, edit
and import; only org admins can delete a client or wipe all data. The chat reads the same data when
CHAT_PRODUCT_ADAPTER=store. Files are sent as the raw request body (``POST /chat/data/imports?filename=…``).
"""

from __future__ import annotations

import functools
import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from chat_service.data.importer import FIELDS, PLATFORM_LABELS, PLATFORMS, TEMPLATE_CSV, ImportFileError, read_table
from chat_service.data.store import DataError, NotFound
from chat_service.principal import Principal

Platform = Literal[tuple(PLATFORMS)]  # type: ignore[valid-type]
Status = Literal["active", "paused", "ended"]


class ClientBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class CampaignCreate(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    platform: Platform
    status: Status = "active"
    budget: Decimal | None = Field(default=None, ge=0, le=Decimal("1e15"))
    flight_start: date | None = None
    flight_end: date | None = None


class CampaignUpdate(BaseModel):
    client_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    platform: Platform | None = None
    status: Status | None = None
    budget: Decimal | None = Field(default=None, ge=0, le=Decimal("1e15"))
    flight_start: date | None = None
    flight_end: date | None = None


class DailyBody(BaseModel):
    impressions: int = Field(default=0, ge=0)
    clicks: int = Field(default=0, ge=0)
    spend: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e15"))
    conversions: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e12"))
    revenue: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1e15"))


class MappingBody(BaseModel):
    mapping: dict[str, str | None] = Field(default_factory=dict)
    skip_columns: list[str] | None = Field(default=None, max_length=1000)  # extra columns not to keep
    keep_columns: list[str] | None = Field(default=None, max_length=1000)  # skipped columns to keep again
    breakdown_columns: list[str] | None = Field(default=None, max_length=50)  # columns that split rows (e.g. a variant)
    not_breakdown_columns: list[str] | None = Field(default=None, max_length=50)  # keep as plain fields instead


class FieldUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    unit: Literal["money", "count", "number", "percent", "text"] | None = None
    aggregation: Literal["sum", "weighted_avg", "avg", "last", "none"] | None = None
    weight: Literal["impressions", "clicks", "conversions", "spend"] | None = None
    description: str | None = Field(default=None, max_length=1000)
    hidden: bool | None = None


# The core measures: fixed columns, the same for every organisation. Ratios are worked out from their totals.
CORE_FIELDS = [
    {"key": "spend", "label": "Spend", "unit": "money", "how": "added up"},
    {"key": "impressions", "label": "Impressions", "unit": "count", "how": "added up"},
    {"key": "clicks", "label": "Clicks", "unit": "count", "how": "added up"},
    {"key": "conversions", "label": "Conversions", "unit": "count", "how": "added up"},
    {"key": "revenue", "label": "Revenue", "unit": "money", "how": "added up"},
    {"key": "ctr_pct", "label": "CTR", "unit": "percent", "how": "clicks ÷ impressions, from the totals"},
    {"key": "cpc", "label": "CPC", "unit": "money", "how": "spend ÷ clicks, from the totals"},
    {"key": "cpm", "label": "CPM", "unit": "money", "how": "spend ÷ impressions × 1,000, from the totals"},
    {"key": "cpa", "label": "CPA", "unit": "money", "how": "spend ÷ conversions, from the totals"},
    {"key": "roas", "label": "ROAS", "unit": "number", "how": "revenue ÷ spend, from the totals"},
]


class CommitBody(BaseModel):
    client_name: str | None = Field(default=None, max_length=200)
    platform: Platform | None = None


def _errors(fn):
    """Turn store errors into HTTP errors with the store's own (user-facing) message."""

    @functools.wraps(fn)  # FastAPI reads the handler's parameters through __wrapped__
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except (DataError, ImportFileError) as exc:
            raise HTTPException(422, str(exc)) from exc

    return wrapper


def register_data_routes(app: FastAPI, services, principal, audited) -> None:
    def can_edit(p: Principal, svc) -> bool:
        s = svc.settings
        if p.restricted:  # limited to some clients: imports and edits could touch any client, so read only
            return False
        return p.has_role(s.data_editor_role) or p.has_role(s.org_admin_role) or p.has_role(s.staff_role)

    async def editor(p: Principal = Depends(principal), svc=Depends(services)) -> Principal:
        if not can_edit(p, svc):
            raise HTTPException(403, "your role can view this data but not change it")
        return p

    async def admin(p: Principal = Depends(principal), svc=Depends(services)) -> Principal:
        if p.restricted or not (p.has_role(svc.settings.org_admin_role) or p.has_role(svc.settings.staff_role)):
            raise HTTPException(403, "only an org admin can delete clients or all data")
        return p

    # ------------------------------------------------------------------ overview

    @app.get("/chat/data/summary")
    async def data_summary(p: Principal = Depends(principal), svc=Depends(services)) -> dict[str, Any]:
        return {
            **(await svc.data.for_clients(p.client_ids).summary(p.org_id)),
            "can_edit": can_edit(p, svc),
            "can_delete": not p.restricted
            and (p.has_role(svc.settings.org_admin_role) or p.has_role(svc.settings.staff_role)),
            "assistant_reads_this_data": svc.settings.product_adapter == "store",
            "limited_to_some_clients": p.restricted,
            "platforms": [{"id": k, "label": PLATFORM_LABELS[k]} for k in PLATFORMS],
            "fields": list(FIELDS),
            "max_upload_bytes": svc.settings.data_import_max_bytes,
        }

    @app.get("/chat/data/template.csv")
    async def data_template(p: Principal = Depends(principal)) -> Response:
        del p
        return Response(
            TEMPLATE_CSV,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="agencyos-import-template.csv"'},
        )

    @app.post("/chat/data/sample", dependencies=[audited("data_sample_loaded", "self")])
    @_errors
    async def data_load_sample(p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).load_sample(p.org_id)

    @app.delete("/chat/data/all", dependencies=[audited("data_deleted_all", "self")])
    @_errors
    async def data_delete_all(p: Principal = Depends(admin), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).delete_all(p.org_id)

    # ------------------------------------------------------------------ clients

    @app.get("/chat/data/clients")
    async def data_clients(p: Principal = Depends(principal), svc=Depends(services)):
        return {"clients": await svc.data.for_clients(p.client_ids).list_clients(p.org_id)}

    @app.post("/chat/data/clients", status_code=201, dependencies=[audited("data_client_created", "self")])
    @_errors
    async def data_create_client(body: ClientBody, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).create_client(p.org_id, body.name)

    @app.patch("/chat/data/clients/{client_id}", dependencies=[audited("data_client_renamed", "self")])
    @_errors
    async def data_rename_client(
        client_id: str, body: ClientBody, p: Principal = Depends(editor), svc=Depends(services)
    ):
        return await svc.data.for_clients(p.client_ids).rename_client(p.org_id, client_id, body.name)

    @app.delete("/chat/data/clients/{client_id}", dependencies=[audited("data_client_deleted", "self")])
    @_errors
    async def data_delete_client(client_id: str, p: Principal = Depends(admin), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).delete_client(p.org_id, client_id)

    # ------------------------------------------------------------------ campaigns and daily results

    @app.get("/chat/data/campaigns")
    async def data_campaigns(
        client_id: str | None = Query(default=None, max_length=64),
        p: Principal = Depends(principal),
        svc=Depends(services),
    ):
        return {"campaigns": await svc.data.for_clients(p.client_ids).list_campaigns(p.org_id, client_id)}

    @app.post("/chat/data/campaigns", status_code=201, dependencies=[audited("data_campaign_created", "self")])
    @_errors
    async def data_create_campaign(body: CampaignCreate, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).save_campaign(p.org_id, body.model_dump())

    @app.patch("/chat/data/campaigns/{campaign_id}", dependencies=[audited("data_campaign_updated", "self")])
    @_errors
    async def data_update_campaign(
        campaign_id: str, body: CampaignUpdate, p: Principal = Depends(editor), svc=Depends(services)
    ):
        return await svc.data.for_clients(p.client_ids).save_campaign(
            p.org_id, body.model_dump(exclude_unset=True), campaign_id
        )

    @app.delete("/chat/data/campaigns/{campaign_id}", dependencies=[audited("data_campaign_deleted", "self")])
    @_errors
    async def data_delete_campaign(campaign_id: str, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).delete_campaign(p.org_id, campaign_id)

    @app.get("/chat/data/campaigns/{campaign_id}/daily")
    @_errors
    async def data_daily(
        campaign_id: str,
        limit: int = Query(default=62, ge=1, le=400),
        p: Principal = Depends(principal),
        svc=Depends(services),
    ):
        campaign = await svc.data.for_clients(p.client_ids).get_campaign(p.org_id, campaign_id)
        return {
            "campaign": campaign,
            "days": await svc.data.for_clients(p.client_ids).list_daily(p.org_id, campaign_id, limit),
        }

    @app.put("/chat/data/campaigns/{campaign_id}/daily/{day}", dependencies=[audited("data_daily_saved", "self")])
    @_errors
    async def data_put_daily(
        campaign_id: str, day: date, body: DailyBody, p: Principal = Depends(editor), svc=Depends(services)
    ):
        return await svc.data.for_clients(p.client_ids).put_daily(p.org_id, campaign_id, day, body.model_dump())

    @app.delete("/chat/data/campaigns/{campaign_id}/daily/{day}", dependencies=[audited("data_daily_deleted", "self")])
    @_errors
    async def data_delete_daily(campaign_id: str, day: date, p: Principal = Depends(editor), svc=Depends(services)):
        await svc.data.for_clients(p.client_ids).delete_daily(p.org_id, campaign_id, day)
        return {"deleted": True}

    # ------------------------------------------------------------------ file imports

    @app.post("/chat/data/imports", status_code=201)
    @_errors
    async def data_upload(
        request: Request,
        filename: str = Query(min_length=1, max_length=255),
        p: Principal = Depends(editor),
        svc=Depends(services),
    ):
        """Upload a file as the request body. Nothing is saved to the campaign data until the import is committed."""
        body = await request.body()
        table = read_table(body, filename)
        result = await svc.data.for_clients(p.client_ids).create_import(
            p.org_id, p.user_id, p.display_name, filename, table
        )
        await svc.audit.record(p, "data_import_uploaded", p.org_id, {"filename": filename, "bytes": len(body)})
        return result

    @app.get("/chat/data/imports")
    async def data_imports(p: Principal = Depends(principal), svc=Depends(services)):
        return {"imports": await svc.data.for_clients(p.client_ids).list_imports(p.org_id)}

    @app.get("/chat/data/imports/{import_id}")
    @_errors
    async def data_import(import_id: uuid.UUID, p: Principal = Depends(principal), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).get_import(p.org_id, import_id)

    @app.put("/chat/data/imports/{import_id}/mapping")
    @_errors
    async def data_import_mapping(
        import_id: uuid.UUID, body: MappingBody, p: Principal = Depends(editor), svc=Depends(services)
    ):
        unknown = set(body.mapping) - set(FIELDS)
        if unknown:
            raise HTTPException(422, f"unknown fields: {', '.join(sorted(unknown))}")
        return await svc.data.for_clients(p.client_ids).remap_import(
            p.org_id,
            import_id,
            body.mapping,
            body.skip_columns,
            body.keep_columns,
            body.breakdown_columns,
            body.not_breakdown_columns,
        )

    @app.post("/chat/data/imports/{import_id}/commit", dependencies=[audited("data_import_committed", "self")])
    @_errors
    async def data_import_commit(
        import_id: uuid.UUID, body: CommitBody, p: Principal = Depends(editor), svc=Depends(services)
    ):
        return await svc.data.for_clients(p.client_ids).commit_import(
            p.org_id, import_id, body.client_name, body.platform
        )

    @app.delete("/chat/data/imports/{import_id}")
    @_errors
    async def data_import_discard(import_id: uuid.UUID, p: Principal = Depends(editor), svc=Depends(services)):
        await svc.data.for_clients(p.client_ids).discard_import(p.org_id, import_id)
        return {"discarded": True}

    # ------------------------------------------------------------------ the field catalogue

    @app.get("/chat/data/fields")
    async def data_fields(p: Principal = Depends(principal), svc=Depends(services)):
        return {
            "core": [{**f, "core": True} for f in CORE_FIELDS],
            "fields": await svc.data.for_clients(p.client_ids).list_fields(p.org_id),
            "breakdowns": await svc.charts.for_clients(p.client_ids).breakdowns(p.org_id),
            "can_edit": can_edit(p, svc),
        }

    @app.patch("/chat/data/fields/{key}", dependencies=[audited("data_field_updated", "self")])
    @_errors
    async def data_field_update(key: str, body: FieldUpdate, p: Principal = Depends(editor), svc=Depends(services)):
        return await svc.data.for_clients(p.client_ids).update_field(p.org_id, key, body.model_dump(exclude_unset=True))
