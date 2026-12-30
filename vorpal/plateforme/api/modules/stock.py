"""Routes HTTP du Stock (brique I2).

Aucun module métier importé (R1) : la façade ``module.api`` est appelée par typage structurel. Permission
ET module actif sont vérifiés sur chaque route. L'entreprise vient de la session. L'audit signé est écrit
par les services du module. Aucune ressource n'est versionnée : ``If-Match`` est refusé.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_permission
from vorpal.plateforme.api.encoding import jsonable, parse_client_uuid
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.filters import parse_list_query
from vorpal.plateforme.api.idempotency import (
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
)
from vorpal.plateforme.api.pagination import CursorCodec, paginate
from vorpal.plateforme.api.schemas import stock as out
from vorpal.plateforme.api.schemas.declare import CONFLICT, LISTING, contract

BASE = "/stock"

_VIEW_GUARD = require_permission("stock.view")
_CREATE_GUARD = require_permission("stock.create")
_COUNT_GUARD = require_permission("stock.inventory")
_ADMIN_GUARD = require_permission("stock.admin")


def _api(access: Access) -> Any:
    api = getattr(access.tenant.module("stock"), "api", None)
    if api is None:
        raise ApiError(503, "module_unavailable", "Le Stock n'est pas prêt pour cette entreprise.")
    return api


def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    _api(access)
    return access


def _create(access: Annotated[Access, Depends(_CREATE_GUARD)]) -> Access:
    _api(access)
    return access


def _count(access: Annotated[Access, Depends(_COUNT_GUARD)]) -> Access:
    _api(access)
    return access


def _admin(access: Annotated[Access, Depends(_ADMIN_GUARD)]) -> Access:
    _api(access)
    return access


View = Annotated[Access, Depends(_view)]
Create = Annotated[Access, Depends(_create)]
Counter = Annotated[Access, Depends(_count)]
Admin = Annotated[Access, Depends(_admin)]
ServicesDep = Annotated[ApiServices, Depends(get_services)]
Key = Annotated[IdempotencyRequest, Depends(make_idempotency_dependency(required=True))]
CountId = Annotated[str, Path(min_length=36, max_length=36)]

NewCode = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
AnyCode = Annotated[str, Field(min_length=1, max_length=64)]
Quantity = Annotated[str, Field(pattern=r"^\d{1,11}(\.\d{1,6})?$")]
Cost = Annotated[str, Field(pattern=r"^\d{1,11}(\.\d{1,6})?$")]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ItemIn(_Body):
    code: NewCode
    name: str = Field(min_length=1, max_length=255)
    unit: str | None = Field(None, min_length=1, max_length=32)
    currency: Literal["USD", "CDF"] | None = None
    quantity_decimals: int | None = Field(None, ge=0, le=6)
    category: str = Field("", max_length=128)
    reorder_threshold: Quantity | None = None


class ItemPatch(_Body):
    code: AnyCode
    name: str | None = Field(None, min_length=1, max_length=255)
    category: str | None = Field(None, max_length=128)
    reorder_threshold: Quantity | None = None


class StatusIn(_Body):
    code: AnyCode
    active: bool


class WarehouseIn(_Body):
    code: NewCode
    name: str = Field(min_length=1, max_length=255)


class MovementIn(_Body):
    id: str
    kind: Literal["receipt", "issue", "transfer"]
    item_code: AnyCode
    warehouse_code: AnyCode
    to_warehouse_code: AnyCode | None = None
    movement_date: date
    quantity: Quantity
    unit_cost: Cost | None = None
    reason: str = Field("", max_length=500)


class CountIn(_Body):
    id: str
    warehouse_code: AnyCode
    count_date: date
    notes: str = Field("", max_length=500)


class CountLineIn(_Body):
    item_code: AnyCode
    counted_quantity: Quantity
    unit_cost: Cost | None = None


def _data(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", jsonable(value))


def _no_if_match(request: Request) -> None:
    if request.headers.get("If-Match") is not None:
        raise ApiError(400, "if_match_unsupported", "If-Match n'est pas pris en charge ici.")


def _idempotent(
    access: Access, services: ApiServices, idem: IdempotencyRequest, run: Callable[[], StoredResponse]
) -> Response:
    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=run,
    )


def _listing(request: Request, access: Access, services: ApiServices, resource: str) -> dict[str, Any]:
    port = _api(access).list_port(resource)
    query = parse_list_query(request.query_params.multi_items(), port.fields())
    return paginate(
        port,
        query,
        codec=CursorCodec(services.cursor_key),
        entreprise_id=access.tenant.entreprise_id,
        serialize=jsonable,
    )


router = APIRouter(tags=["Stock"])


# ------------------------------------------------------------------ articles, entrepôts, alertes
@router.get(f"{BASE}/items", response_model=None, responses=contract(out.ItemPage, errors=LISTING))
def list_items(request: Request, access: View, services: ServicesDep) -> dict[str, Any]:
    return _listing(request, access, services, "items")


@router.post(
    f"{BASE}/items",
    status_code=201,
    response_model=None,
    responses=contract(out.ItemOut, status=201, errors=CONFLICT),
)
def create_item(body: ItemIn, access: Create) -> dict[str, Any]:
    return _data(_api(access).create_item(access.user, **body.model_dump()))


@router.patch(f"{BASE}/items", response_model=None, responses=contract(out.ItemOut, errors=CONFLICT))
def update_item(body: ItemPatch, request: Request, access: Create) -> dict[str, Any]:
    _no_if_match(request)
    changes = body.model_dump(exclude_unset=True, exclude={"code"})
    return _data(_api(access).update_item(access.user, body.code, changes))


@router.post(
    f"{BASE}/items/status", response_model=None, responses=contract(out.ItemOut, errors=CONFLICT)
)
def item_status(body: StatusIn, access: Admin) -> dict[str, Any]:
    return _data(_api(access).set_item_active(access.user, body.code, body.active))


@router.get(f"{BASE}/warehouses", response_model=None, responses=contract(out.WarehouseList))
def list_warehouses(access: View) -> dict[str, Any]:
    return _data(_api(access).warehouses(access.user))


@router.post(
    f"{BASE}/warehouses",
    status_code=201,
    response_model=None,
    responses=contract(out.WarehouseOut, status=201, errors=CONFLICT),
)
def create_warehouse(body: WarehouseIn, access: Admin) -> dict[str, Any]:
    return _data(_api(access).create_warehouse(access.user, body.code, body.name))


@router.post(
    f"{BASE}/warehouses/status",
    response_model=None,
    responses=contract(out.WarehouseOut, errors=CONFLICT),
)
def warehouse_status(body: StatusIn, access: Admin) -> dict[str, Any]:
    return _data(_api(access).set_warehouse_active(access.user, body.code, body.active))


@router.get(f"{BASE}/alerts", response_model=None, responses=contract(out.AlertList))
def list_alerts(access: View) -> dict[str, Any]:
    return _data(_api(access).alerts(access.user))


# ------------------------------------------------------------------ mouvements
@router.get(
    f"{BASE}/movements", response_model=None, responses=contract(out.MovementPage, errors=LISTING)
)
def list_movements(request: Request, access: View, services: ServicesDep) -> dict[str, Any]:
    return _listing(request, access, services, "movements")


@router.post(
    f"{BASE}/movements",
    status_code=201,
    response_model=None,
    responses=contract(out.MovementList, status=201, errors=CONFLICT),
)
def post_movement(
    body: MovementIn, request: Request, access: Create, services: ServicesDep, idem: Key
) -> Response:
    _no_if_match(request)
    reference = parse_client_uuid(body.id, field_name="id")

    def run() -> StoredResponse:
        values = body.model_dump(exclude={"id"})
        result = _data(_api(access).move(access.user, reference=reference, **values))
        return StoredResponse(201, result, {})

    return _idempotent(access, services, idem, run)


# ------------------------------------------------------------------ inventaires
@router.get(f"{BASE}/counts", response_model=None, responses=contract(out.CountPage, errors=LISTING))
def list_counts(request: Request, access: View, services: ServicesDep) -> dict[str, Any]:
    return _listing(request, access, services, "counts")


@router.get(f"{BASE}/counts/{{count_id}}", response_model=None, responses=contract(out.CountOut))
def get_count(count_id: CountId, access: View) -> dict[str, Any]:
    return _data(_api(access).get_count(access.user, count_id))


@router.post(
    f"{BASE}/counts",
    status_code=201,
    response_model=None,
    responses=contract(out.CountOut, status=201, errors=CONFLICT),
)
def open_count(
    body: CountIn, request: Request, access: Counter, services: ServicesDep, idem: Key
) -> Response:
    _no_if_match(request)
    count_id = parse_client_uuid(body.id, field_name="id")

    def run() -> StoredResponse:
        count = _data(
            _api(access).open_count(
                access.user, count_id, body.warehouse_code, body.count_date, body.notes
            )
        )
        return StoredResponse(201, count, {})

    return _idempotent(access, services, idem, run)


@router.post(
    f"{BASE}/counts/{{count_id}}/lines",
    response_model=None,
    responses=contract(out.CountOut, errors=CONFLICT),
)
def record_count(count_id: CountId, body: CountLineIn, access: Counter) -> dict[str, Any]:
    return _data(
        _api(access).record_count(
            access.user, count_id, body.item_code, body.counted_quantity, body.unit_cost
        )
    )


@router.post(
    f"{BASE}/counts/{{count_id}}/validate",
    response_model=None,
    responses=contract(out.CountOut, errors=CONFLICT),
)
def validate_count(
    count_id: CountId, request: Request, access: Counter, services: ServicesDep, idem: Key
) -> Response:
    _no_if_match(request)

    def run() -> StoredResponse:
        return StoredResponse(200, _data(_api(access).validate_count(access.user, count_id)), {})

    return _idempotent(access, services, idem, run)


@router.post(
    f"{BASE}/counts/{{count_id}}/cancel",
    response_model=None,
    responses=contract(out.CountOut, errors=CONFLICT),
)
def cancel_count(count_id: CountId, access: Counter) -> dict[str, Any]:
    return _data(_api(access).cancel_count(access.user, count_id))
