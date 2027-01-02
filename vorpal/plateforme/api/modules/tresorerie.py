"""Routes de la Trésorerie.

Aucun module métier importé : la façade ``module.api`` est appelée par typage structurel. Avant
chaque lecture, les encaissements de Ventes manquants sont reportés (rejouable, sans doublon).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_permission
from vorpal.plateforme.api.encoding import jsonable, parse_client_uuid
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.idempotency import (
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
)
from vorpal.plateforme.api.schemas import treasury as out
from vorpal.plateforme.api.schemas.declare import CONFLICT, contract, file_contract
from vorpal.plateforme.api.treasury_bridge import module_api, sales_receipts
from vorpal.plateforme.exports.xlsx import (
    XLSX_MEDIA_TYPE,
    Column,
    XlsxError,
    build_workbook,
)

BASE = "/treasury"


def _api(access: Access) -> Any:
    api = module_api(access, "tresorerie")
    if api is None:
        raise ApiError(503, "module_unavailable", "La Trésorerie n'est pas prête pour cette entreprise.")
    return api


_VIEW_GUARD = require_permission("tresorerie.view")


def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    _api(access)
    return access


_REPORT_GUARD = require_permission("tresorerie.report")


def _report(access: Annotated[Access, Depends(_REPORT_GUARD)]) -> Access:
    _api(access)
    return access


_RECORD_GUARD = require_permission("tresorerie.record")


def _record(access: Annotated[Access, Depends(_RECORD_GUARD)]) -> Access:
    _api(access)
    return access


_COUNT_GUARD = require_permission("tresorerie.count")


def _count(access: Annotated[Access, Depends(_COUNT_GUARD)]) -> Access:
    _api(access)
    return access


_APPROVE_GUARD = require_permission("tresorerie.approve")


def _approve(access: Annotated[Access, Depends(_APPROVE_GUARD)]) -> Access:
    _api(access)
    return access


_ADMIN_GUARD = require_permission("tresorerie.admin")


def _admin(access: Annotated[Access, Depends(_ADMIN_GUARD)]) -> Access:
    _api(access)
    return access


View = Annotated[Access, Depends(_view)]
Report = Annotated[Access, Depends(_report)]
Record = Annotated[Access, Depends(_record)]
Count = Annotated[Access, Depends(_count)]
Approve = Annotated[Access, Depends(_approve)]
Admin = Annotated[Access, Depends(_admin)]
Services = Annotated[ApiServices, Depends(get_services)]
Key = Annotated[IdempotencyRequest, Depends(make_idempotency_dependency(required=True))]
Id = Annotated[str, Path(min_length=1, max_length=64)]
Amount = Annotated[str, Field(min_length=1, max_length=18, pattern=r"^\d{1,13}(\.\d{1,2})?$")]
Text = Annotated[str, Field(min_length=1, max_length=500)]
Name = Annotated[str, Field(min_length=1, max_length=255)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TreasuryAccountIn(_Body):
    id: str
    name: str = Field(min_length=1, max_length=128)
    kind: Literal["cash", "bank", "mpesa", "airtel", "orange"]
    currency: Literal["USD", "CDF"]


class TreasuryActiveIn(_Body):
    active: bool


class TreasuryThresholdsIn(_Body):
    approval_usd: Amount | None = None
    approval_cdf: Amount | None = None
    receipt_usd: Amount | None = None
    receipt_cdf: Amount | None = None


class TreasuryFileIn(_Body):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=2_800_000)


class TreasuryMovementIn(_Body):
    id: str
    type: Literal["in", "out", "transfer"]
    account_id: str = Field(min_length=1, max_length=64)
    to_account_id: str | None = Field(None, min_length=1, max_length=64)
    amount: Amount
    to_amount: Amount | None = None
    movement_date: date
    reason: Text
    category: str = Field(min_length=1, max_length=32)
    counterparty: str = Field("", max_length=255)
    attachment: TreasuryFileIn | None = None


class TreasurySupplierPaymentIn(_Body):
    id: str
    invoice_id: str = Field(min_length=1, max_length=64)
    account_id: str = Field(min_length=1, max_length=64)
    amount: Amount
    settled_amount: Amount | None = None
    movement_date: date
    reason: Text
    attachment: TreasuryFileIn | None = None


class TreasuryNoteIn(_Body):
    reason: str = Field("", max_length=500)


class TreasuryReasonIn(_Body):
    reason: Text


class TreasuryAssignIn(_Body):
    account_id: str = Field(min_length=1, max_length=64)


class TreasuryClosingIn(_Body):
    id: str
    account_id: str = Field(min_length=1, max_length=64)
    counted: Amount


class TreasuryExplainIn(_Body):
    explanation: Text


def _once(
    access: Access, services: ApiServices, idem: IdempotencyRequest, status: int, run: Callable[[], Any]
) -> Response:
    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=lambda: StoredResponse(status, jsonable(run()), {}),
    )


def _synced(access: Access) -> list[dict[str, Any]]:
    """Reporte les encaissements manquants et rend ceux qui restent à affecter."""
    waiting: list[dict[str, Any]] = _api(access).sync_receipts(sales_receipts(access))
    return waiting


router = APIRouter(tags=["Trésorerie"])


@router.get(f"{BASE}/accounts", response_model=None, responses=contract(out.TreasuryAccountList))
def list_accounts(access: View) -> dict[str, Any]:
    _synced(access)
    return {"items": _api(access).accounts(access.user)}


@router.post(f"{BASE}/accounts", status_code=201, response_model=None,
             responses=contract(out.TreasuryAccountOut, status=201, errors=CONFLICT))
def create_account(body: TreasuryAccountIn, access: Admin) -> Any:
    ident = parse_client_uuid(body.id, field_name="id")
    _api(access).create_account(access.user, ident, body.name, body.kind, body.currency)
    _synced(access)
    return next(a for a in _api(access).accounts(access.user) if a["id"] == ident)


@router.post(f"{BASE}/accounts/{{account_id}}/status", response_model=None,
             responses=contract(out.TreasuryAccountOut, errors=CONFLICT))
def account_status(account_id: Id, body: TreasuryActiveIn, access: Admin) -> Any:
    return _api(access).set_account_active(access.user, account_id, body.active)


@router.get(f"{BASE}/settings", response_model=None, responses=contract(out.TreasuryThresholdsOut))
def get_thresholds(access: Report) -> Any:
    return _api(access).settings()


@router.put(f"{BASE}/settings", response_model=None, responses=contract(out.TreasuryThresholdsOut))
def put_thresholds(body: TreasuryThresholdsIn, access: Admin) -> Any:
    return _api(access).set_settings(access.user, body.model_dump())


def _filters(
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    account_id: Annotated[str | None, Query(max_length=64)] = None,
    category: Annotated[str | None, Query(max_length=32)] = None,
    person: Annotated[str | None, Query(max_length=255)] = None,
    status: Annotated[Literal["PENDING", "VALIDATED", "REJECTED"] | None, Query()] = None,
) -> dict[str, Any]:
    return {"date_from": date_from, "date_to": date_to, "account_id": account_id,
            "category": category, "person": person, "status": status}


Filters = Annotated[dict[str, Any], Depends(_filters)]


@router.get(f"{BASE}/movements", response_model=None, responses=contract(out.TreasuryMovementReport))
def list_movements(access: Report, filters: Filters) -> Any:
    _synced(access)
    return _api(access).movements(**filters)


@router.get(f"{BASE}/movements.xlsx", response_class=Response,
            responses=file_contract(XLSX_MEDIA_TYPE, description="Mouvements filtrés."))
def export_movements(access: Report, filters: Filters) -> Response:
    _synced(access)
    columns = [Column("Date", "date"), Column("Compte", "text"), Column("Sens", "text"),
               Column("Montant", "amount"), Column("Devise", "text"), Column("Catégorie", "text"),
               Column("Bénéficiaire / payeur", "text"), Column("Motif", "text"), Column("Saisi par", "text"),
               Column("Approuvé / rejeté par", "text"), Column("État", "text"), Column("Facture réglée", "amount"),
               Column("Devise réglée", "text")]
    rows = (
        [date.fromisoformat(r["movement_date"]), r["account_name"], r["direction"], Decimal(r["amount"]),
         r["currency"], r["category"], r["counterparty"], r["reason"], r["created_by"], r["approved_by"] or "",
         r["status"], None if r["settled_amount"] is None else Decimal(r["settled_amount"]),
         r["settled_currency"] or ""]
        for r in _api(access).movements(**filters)["items"]
    )
    try:
        content = build_workbook(columns, rows, sheet_title="Tresorerie")
    except XlsxError as exc:
        raise ApiError(409, "export_unavailable", str(exc)) from exc
    return Response(content, media_type=XLSX_MEDIA_TYPE,
                    headers={"Content-Disposition": 'attachment; filename="tresorerie.xlsx"'})


@router.post(f"{BASE}/movements", status_code=201, response_model=None,
             responses=contract(out.TreasuryMovementList, status=201, errors=CONFLICT))
def record_movement(body: TreasuryMovementIn, access: Record, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")
    values = body.model_dump(exclude={"id", "type"})

    def run() -> Any:
        return {"items": _api(access).record(access.user, movement_id=ident, kind=body.type, **values)}

    return _once(access, services, idem, 201, run)


@router.post(f"{BASE}/movements/{{movement_id}}/approve", response_model=None,
             responses=contract(out.TreasuryMovementList, errors=CONFLICT))
def approve_movement(movement_id: Id, access: Approve, services: Services, idem: Key) -> Response:
    return _once(access, services, idem, 200,
                 lambda: {"items": _api(access).decide(access.user, movement_id, approve=True)})


@router.post(f"{BASE}/movements/{{movement_id}}/reject", response_model=None,
             responses=contract(out.TreasuryMovementList, errors=CONFLICT))
def reject_movement(movement_id: Id, body: TreasuryNoteIn, access: Approve, services: Services, idem: Key) -> Response:
    return _once(access, services, idem, 200, lambda: {
        "items": _api(access).decide(access.user, movement_id, approve=False, note=body.reason)})


@router.post(f"{BASE}/movements/{{movement_id}}/reverse", status_code=201, response_model=None,
             responses=contract(out.TreasuryMovementList, status=201, errors=CONFLICT))
def reverse_movement(movement_id: Id, body: TreasuryReasonIn, access: Approve, services: Services, idem: Key) -> Response:
    # L'identifiant de la correction dérive de la clé du client : un rejeu n'en crée pas deux.
    ident = str(uuid5(NAMESPACE_URL, f"{access.tenant.entreprise_id}:{movement_id}:{idem.key}"))
    return _once(access, services, idem, 201, lambda: {
        "items": _api(access).reverse(access.user, movement_id, ident, body.reason)})


@router.get(f"{BASE}/movements/{{movement_id}}/attachment", response_class=Response,
            responses=file_contract("application/octet-stream", description="Justificatif."))
def download_attachment(movement_id: Id, access: Report) -> Response:
    filename, content_type, data = _api(access).attachment(movement_id)
    return Response(data, media_type=content_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"})


@router.get(f"{BASE}/unassigned", response_model=None, responses=contract(out.TreasuryUnassignedList))
def list_unassigned(access: Report) -> dict[str, Any]:
    return {"items": _synced(access)}


@router.post(f"{BASE}/unassigned/{{payment_id}}/assign", status_code=201, response_model=None,
             responses=contract(out.TreasuryMovementList, status=201, errors=CONFLICT))
def assign_receipt(payment_id: Id, body: TreasuryAssignIn, access: Record, services: Services, idem: Key) -> Response:
    def run() -> Any:
        found = next((r for r in sales_receipts(access)
                      if r["payment_id"] == payment_id and not r["cancelled"]), None)
        if found is None:
            raise ApiError(404, "not_found", "Encaissement introuvable.")
        return {"items": _api(access).assign_receipt(access.user, found, body.account_id)}

    return _once(access, services, idem, 201, run)


def _invoices(access: Access) -> list[dict[str, Any]]:
    purchases = module_api(access, "achats")
    return [] if purchases is None else purchases.recorded_invoices()


@router.get(f"{BASE}/payables", response_model=None, responses=contract(out.TreasuryPayableList))
def list_payables(access: Report) -> dict[str, Any]:
    invoices = _invoices(access)
    settled = _api(access).invoices_paid([row["id"] for row in invoices])
    items = []
    for row in invoices:
        paid, pending = settled[row["id"]]
        remaining = row["total_ttc"] - paid
        if remaining > 0:
            items.append({
                "invoice_id": row["id"], "reference": row["reference"], "supplier_name": row["supplier_name"],
                "currency": row["currency"], "due_date": row["due_date"].isoformat(),
                "total_ttc": f"{row['total_ttc']:.2f}", "paid": f"{paid:.2f}", "pending": f"{pending:.2f}",
                "remaining": f"{remaining:.2f}",
            })
    return {"items": items}


@router.post(f"{BASE}/supplier-payments", status_code=201, response_model=None,
             responses=contract(out.TreasuryMovementList, status=201, errors=CONFLICT))
def pay_supplier(body: TreasurySupplierPaymentIn, access: Record, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")

    def run() -> Any:
        bill = next((r for r in _invoices(access) if r["id"] == body.invoice_id), None)
        if bill is None:
            raise ApiError(404, "not_found", "Facture fournisseur introuvable.")
        values = body.model_dump(exclude={"id", "invoice_id"})
        return {"items": _api(access).pay_supplier(
            access.user, movement_id=ident, invoice_id=bill["id"], invoice_total=bill["total_ttc"],
            invoice_currency=bill["currency"], invoice_reference=bill["reference"],
            supplier_id=bill["supplier_id"], supplier_name=bill["supplier_name"], **values)}

    return _once(access, services, idem, 201, run)


@router.get(f"{BASE}/closings", response_model=None, responses=contract(out.TreasuryClosingList))
def list_closings(access: Count) -> dict[str, Any]:
    return {"items": _api(access).closings(access.user)}


@router.post(f"{BASE}/closings", status_code=201, response_model=None,
             responses=contract(out.TreasuryClosingOut, status=201, errors=CONFLICT))
def close_account(body: TreasuryClosingIn, access: Count, services: Services, idem: Key) -> Response:
    ident = parse_client_uuid(body.id, field_name="id")

    def run() -> Any:
        _synced(access)
        return _api(access).close(access.user, ident, body.account_id, body.counted)

    return _once(access, services, idem, 201, run)


@router.post(f"{BASE}/closings/{{closing_id}}/explain", response_model=None,
             responses=contract(out.TreasuryClosingOut, errors=CONFLICT))
def explain_closing(closing_id: Id, body: TreasuryExplainIn, access: Count, services: Services, idem: Key) -> Response:
    return _once(access, services, idem, 200,
                 lambda: _api(access).explain(access.user, closing_id, body.explanation))


