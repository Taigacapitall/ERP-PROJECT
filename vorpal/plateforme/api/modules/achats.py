"""Routes HTTP des Achats (I1, ADR-054). Aucun module métier importé (R1) : façade ``module.api``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, cast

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
from vorpal.plateforme.api.schemas import purchases as out
from vorpal.plateforme.api.schemas.declare import CONFLICT, LISTING, contract
from vorpal.plateforme.api.treasury_bridge import module_api

BASE = "/purchases"


def _api(access: Access) -> Any:
    api = getattr(access.tenant.module("achats"), "api", None)
    if api is None:
        raise ApiError(503, "module_unavailable", "Les Achats ne sont pas prêts pour cette entreprise.")
    return api


_VIEW_GUARD = require_permission("achats.view")
_CREATE_GUARD = require_permission("achats.create")
_APPROVE_GUARD = require_permission("achats.approve")
_RECEIVE_GUARD = require_permission("achats.receive")
_ADMIN_GUARD = require_permission("achats.admin")


def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    _api(access)
    return access


def _create(access: Annotated[Access, Depends(_CREATE_GUARD)]) -> Access:
    _api(access)
    return access


def _approve(access: Annotated[Access, Depends(_APPROVE_GUARD)]) -> Access:
    _api(access)
    return access


def _receive(access: Annotated[Access, Depends(_RECEIVE_GUARD)]) -> Access:
    _api(access)
    return access


def _admin(access: Annotated[Access, Depends(_ADMIN_GUARD)]) -> Access:
    _api(access)
    return access


View = Annotated[Access, Depends(_view)]
Create = Annotated[Access, Depends(_create)]
Approve = Annotated[Access, Depends(_approve)]
Receive = Annotated[Access, Depends(_receive)]
Admin = Annotated[Access, Depends(_admin)]
Services = Annotated[ApiServices, Depends(get_services)]
Key = Annotated[IdempotencyRequest, Depends(make_idempotency_dependency(required=True))]
Id = Annotated[str, Path(min_length=1, max_length=64)]
Decimal2 = Annotated[str, Field(pattern=r"^\d{1,12}(\.\d{1,4})?$")]
CurrencyIn = Annotated[str, Field(pattern=r"^(USD|CDF)$")]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SupplierIn(_Body):
    id: str
    name: str = Field(min_length=1, max_length=255)
    nif: str | None = Field(None, max_length=64)
    payment_terms_days: int = Field(30, ge=0, le=365)
    preferred_currency: CurrencyIn = "USD"


class OrderLineIn(_Body):
    item_code: str = Field(min_length=1, max_length=64)
    designation: str = Field(min_length=1, max_length=255)
    quantity: Decimal2
    unit_price_ht: Decimal2
    vat_rate: Decimal2 | None = None  # absent : taux du choix, sinon taux par défaut du module
    vat_code: str | None = Field(None, max_length=32)
    stocked: bool = True


class OrderIn(_Body):
    id: str
    supplier_id: str = Field(min_length=1, max_length=64)
    order_date: date
    currency: CurrencyIn | None = None
    lines: list[OrderLineIn] = Field(min_length=1, max_length=200)


class QuantityIn(_Body):
    order_line_id: str = Field(min_length=1, max_length=64)
    quantity: Decimal2


class InvoiceLineIn(QuantityIn):
    unit_price_ht: Decimal2 | None = None


class ReceiptIn(_Body):
    id: str
    receipt_date: date
    lines: list[QuantityIn] = Field(min_length=1, max_length=200)


class InvoiceIn(_Body):
    id: str
    purchase_order_id: str = Field(min_length=1, max_length=64)
    reference: str = Field(min_length=1, max_length=64)
    invoice_date: date
    due_date: date | None = None
    lines: list[InvoiceLineIn] = Field(min_length=1, max_length=200)


def _stock(access: Access) -> Any | None:
    """Façade du Stock, ou ``None`` si l'entreprise n'a pas activé ce module."""
    tenant = access.tenant
    if "stock" not in tenant.modules and "stock" not in tenant.skipped:
        return None
    api = getattr(tenant.module("stock"), "api", None)  # activé mais en panne : refus
    if api is None:
        raise ApiError(503, "module_unavailable", "Le Stock n'est pas prêt pour cette entreprise.")
    return api


def _receipt_guard(access: Access) -> Callable[[str, str, list[Any]], None] | None:
    stock = _stock(access)
    if stock is None:
        return None

    def guard(currency: str, warehouse_code: str, lines: list[Any]) -> None:
        problem = stock.receipt_problem(
            warehouse_code=warehouse_code, currency=currency, lines=lines
        )
        if problem is not None:
            raise ApiError(409, problem[0], problem[1])

    return guard


def _data(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", jsonable(value))


def _once(access: Access, services: ApiServices, idem: IdempotencyRequest, run: Callable[[], Any]) -> Response:
    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=lambda: StoredResponse(201, _data(run()), {}),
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


router = APIRouter(tags=["Achats"])


@router.get(f"{BASE}/suppliers", response_model=None, responses=contract(out.SupplierPage, errors=LISTING))
def list_suppliers(request: Request, access: View, services: Services) -> dict[str, Any]:
    return _listing(request, access, services, "purchase_suppliers")


@router.get(f"{BASE}/suppliers/{{supplier_id}}", response_model=None, responses=contract(out.SupplierOut))
def get_supplier(supplier_id: Id, access: View) -> dict[str, Any]:
    return _data(_api(access).supplier(supplier_id))


@router.post(f"{BASE}/suppliers", status_code=201, response_model=None,
             responses=contract(out.SupplierOut, status=201, errors=CONFLICT))
def create_supplier(body: SupplierIn, access: Create, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")
    return _once(access, services, idem, lambda: _api(access).create_supplier(
        access.user, supplier_id=ident, name=body.name, nif=body.nif,
        payment_terms_days=body.payment_terms_days, currency=body.preferred_currency))


@router.post(f"{BASE}/suppliers/{{supplier_id}}/deactivate", response_model=None,
             responses=contract(out.SupplierOut, errors=CONFLICT))
def deactivate_supplier(supplier_id: Id, access: Admin) -> dict[str, Any]:
    return _data(_api(access).set_supplier_active(access.user, supplier_id, False))


@router.post(f"{BASE}/suppliers/{{supplier_id}}/activate", response_model=None,
             responses=contract(out.SupplierOut, errors=CONFLICT))
def activate_supplier(supplier_id: Id, access: Admin) -> dict[str, Any]:
    return _data(_api(access).set_supplier_active(access.user, supplier_id, True))


@router.get(f"{BASE}/orders", response_model=None, responses=contract(out.PurchaseOrderPage, errors=LISTING))
def list_orders(request: Request, access: View, services: Services) -> dict[str, Any]:
    return _listing(request, access, services, "purchase_orders")


@router.get(f"{BASE}/orders/{{order_id}}", response_model=None, responses=contract(out.PurchaseOrderOut))
def get_order(order_id: Id, access: View) -> dict[str, Any]:
    return _data(_api(access).order(order_id))


@router.post(f"{BASE}/orders", status_code=201, response_model=None,
             responses=contract(out.PurchaseOrderOut, status=201, errors=CONFLICT))
def create_order(body: OrderIn, access: Create, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")
    return _once(access, services, idem, lambda: _api(access).create_order(
        access.user, order_id=ident, supplier_id=body.supplier_id, order_date=body.order_date,
        currency=body.currency, lines=[line.model_dump() for line in body.lines]))


@router.post(f"{BASE}/orders/{{order_id}}/confirm", response_model=None,
             responses=contract(out.PurchaseOrderOut, errors=CONFLICT))
def confirm_order(order_id: Id, access: Approve) -> dict[str, Any]:
    return _data(_api(access).order_action(access.user, order_id, "confirm"))


@router.post(f"{BASE}/orders/{{order_id}}/cancel", response_model=None,
             responses=contract(out.PurchaseOrderOut, errors=CONFLICT))
def cancel_order(order_id: Id, access: Approve) -> dict[str, Any]:
    return _data(_api(access).order_action(access.user, order_id, "cancel"))


@router.post(f"{BASE}/orders/{{order_id}}/receipts", status_code=201, response_model=None,
             responses=contract(out.ReceiptOut, status=201, errors=CONFLICT))
def receive_goods(order_id: Id, body: ReceiptIn, access: Receive, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")
    return _once(access, services, idem, lambda: _api(access).receive(
        access.user, order_id, receipt_id=ident, receipt_date=body.receipt_date,
        lines=[line.model_dump() for line in body.lines], guard=_receipt_guard(access)))


@router.get(f"{BASE}/catalog", response_model=None, responses=contract(out.PurchaseCatalog))
def purchase_catalog(access: View) -> dict[str, Any]:
    stock = _stock(access)
    catalog = {"warehouse": "ok", "warehouse_code": "MAIN", "items": []} if stock is None else _data(stock.purchase_catalog())
    vat = _data(_api(access).vat_options())
    return {"stock_enabled": stock is not None, **catalog, **vat}


@router.get(f"{BASE}/invoices", response_model=None, responses=contract(out.SupplierInvoicePage, errors=LISTING))
def list_supplier_invoices(request: Request, access: View, services: Services) -> dict[str, Any]:
    return _listing(request, access, services, "purchase_invoices")


@router.get(f"{BASE}/invoices/{{invoice_id}}", response_model=None, responses=contract(out.SupplierInvoiceOut))
def get_supplier_invoice(invoice_id: Id, access: View) -> dict[str, Any]:
    return _data(_api(access).invoice(invoice_id))


@router.post(f"{BASE}/invoices", status_code=201, response_model=None,
             responses=contract(out.SupplierInvoiceOut, status=201, errors=CONFLICT))
def record_supplier_invoice(body: InvoiceIn, access: Create, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")
    return _once(access, services, idem, lambda: _api(access).record_invoice(
        access.user, invoice_id=ident, purchase_order_id=body.purchase_order_id, reference=body.reference,
        invoice_date=body.invoice_date, due_date=body.due_date,
        lines=[line.model_dump() for line in body.lines]))


@router.post(f"{BASE}/invoices/{{invoice_id}}/cancel", response_model=None,
             responses=contract(out.SupplierInvoiceOut, errors=CONFLICT))
def cancel_supplier_invoice(invoice_id: Id, access: Approve) -> dict[str, Any]:
    treasury = module_api(access, "tresorerie")
    if treasury is not None and any(treasury.invoices_paid([invoice_id])[invoice_id]):
        raise ApiError(409, "treasury_invoice_paid", "Facture déjà payée (ou paiement en attente) : corrigez d'abord le paiement en Trésorerie.")
    return _data(_api(access).cancel_invoice(access.user, invoice_id))


@router.get(f"{BASE}/debts", response_model=None, responses=contract(out.DebtList))
def supplier_debts(access: View) -> dict[str, Any]:
    debts = _api(access).debts()
    treasury = module_api(access, "tresorerie")
    if treasury is None:
        return _data(debts)
    invoices = _api(access).recorded_invoices()
    settled = treasury.invoices_paid([row["id"] for row in invoices])
    paid: dict[tuple[str, str], Decimal] = {}
    for row in invoices:
        key = (row["supplier_id"], row["currency"])
        paid[key] = paid.get(key, Decimal("0")) + settled[row["id"]][0]
    for item in debts["items"]:
        item["paid"] = paid.get((item["supplier_id"], item["currency"]), Decimal("0"))
        item["remaining"] = item["total_ttc"] - item["paid"]
    return _data(debts)
