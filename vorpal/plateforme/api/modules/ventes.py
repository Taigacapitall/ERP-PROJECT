"""Routes HTTP du module Ventes (brique D5) : clients, devis, commandes, factures, paiements, impayes.

Ce fichier n'importe AUCUN module metier (regle R1, test d'architecture) : il appelle la facade
`module.api` (`vorpal.modules.ventes.api_facade.SalesApi`) par typage structurel (`SalesApiPort`). Il
n'est charge que par la composition de l'application, jamais par le Core.

Securite (D2) : chaque route est gardee par `require_permission` (session, entreprise de la session,
permission `ventes.*` identique a celle que le service reverifie). L'entreprise n'est JAMAIS lue dans la
requete : aucun corps n'accepte `entreprise_id` (`extra="forbid"`) et les identifiants de chemin ne
designent que des lignes de la base de l'entreprise de la session. Le module doit etre actif pour
l'entreprise (`tenant.module("ventes")` -> 404 `module_unavailable` sinon).

Contrats D3 : listes paginees par curseur (`parse_list_query` + `paginate`), `Idempotency-Key`
(obligatoire sur les operations non rejouables : paiement, avoir, facturation d'une commande),
`ETag` / `If-Match` UNIQUEMENT pour clients, paiements et brouillons de facture. Devis, commandes,
emission, avoir et annulation de facture n'ont pas de garde de version dans leurs services : un `If-Match`
y est refuse (400 `if_match_unsupported`) plutot que d'afficher une garantie qui n'existe pas.

Limites transactionnelles heritees de D3 : l'idempotence est enregistree dans la base de controle,
l'ecriture metier dans la base de l'entreprise. Un plantage entre les deux laisse une cle « en cours »
qui expire (rejeu possible apres expiration) et ne rejoue jamais deux fois la meme reponse ; la protection
contre le doublon repose alors sur l'identifiant fourni par le client (UUID) ou sur la regle metier
(reference de paiement unique, quantites restantes d'une commande).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any, Protocol, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from vorpal.core.errors import ExternalServiceError
from vorpal.plateforme.api.approval_gate import approval_guard
from vorpal.plateforme.api.concurrency import etag_for, parse_if_match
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
from vorpal.plateforme.api.pagination import CursorCodec, ListPort, paginate
from vorpal.plateforme.api.schemas.customers import CustomerOut, CustomerPage
from vorpal.plateforme.api.schemas.declare import (
    CONFLICT,
    IF_MATCH_OPTIONAL,
    IF_MATCH_REQUIRED,
    LISTING,
    contract,
    file_contract,
)
from vorpal.plateforme.api.schemas.invoices import (
    CustomerStatementOut,
    InvoiceOut,
    InvoicePage,
    InvoiceSummaryList,
    InvoiceViewOut,
    TaxGroupList,
    UnpaidInvoicePage,
)
from vorpal.plateforme.api.schemas.orders import OrderOut, OrderPage
from vorpal.plateforme.api.schemas.payments import PaymentOut, PaymentPage
from vorpal.plateforme.api.schemas.quotes import QuoteOut, QuotePage
from vorpal.plateforme.api.treasury_bridge import mirror_sales_payment
from vorpal.plateforme.exports import xlsx as xlsx_export
from vorpal.plateforme.exports.invoices import invoices_workbook

_VIEW_GUARD = require_permission("ventes.view")
_CREATE_GUARD = require_permission("ventes.create")
_CONFIRM_GUARD = require_permission("ventes.confirm")
_ADMIN_GUARD = require_permission("ventes.admin")


def _module_active(access: Access) -> Access:
    """Module Ventes actif pour l'entreprise de la session, sinon 404 `module_unavailable`."""
    sales_api(access)
    return access


# Chaque garde = permission (D2) puis module actif, tous deux resolus AVANT la validation du corps :
# un module inactif repond 404 meme a une requete mal formee. Le garde de permission reste une
# sous-dependance (un seul bail d'entreprise par requete ; la table des routes le retrouve).
def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    return _module_active(access)


def _create(access: Annotated[Access, Depends(_CREATE_GUARD)]) -> Access:
    return _module_active(access)


def _confirm(access: Annotated[Access, Depends(_CONFIRM_GUARD)]) -> Access:
    return _module_active(access)


def _admin(access: Annotated[Access, Depends(_ADMIN_GUARD)]) -> Access:
    return _module_active(access)


VIEW = _view
CREATE = _create
CONFIRM = _confirm
ADMIN = _admin
OPTIONAL_KEY = make_idempotency_dependency(required=False)
REQUIRED_KEY = make_idempotency_dependency(required=True)

API_BASE = "/api/v1"
Id = Annotated[str, Path(min_length=1, max_length=64)]
_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]")


# ---------------------------------------------------------------------- facade (typage structurel)
class SalesApiPort(Protocol):
    """Contrat de `SalesApi` vu par la Plateforme : memes noms de parametres (test de conformite)."""

    def list_port(self, resource: str) -> ListPort: ...

    def get_versioned(self, resource: str, entity_id: str) -> tuple[Any, Any]: ...

    def create_customer(self, actor: Any, *, customer_id: str | None, name: str, nif: str | None,
                        rccm: str | None, address: str | None, contacts: Any,
                        payment_terms_days: int | None, payment_terms_label: str | None,
                        preferred_currency: str | None) -> tuple[Any, Any]: ...

    def update_customer(self, actor: Any, customer_id: str, *, expected_version: int | None,
                        name: str | None, nif: str | None, rccm: str | None, address: str | None,
                        contacts: Any, payment_terms_days: int | None,
                        payment_terms_label: str | None,
                        preferred_currency: str | None) -> tuple[Any, Any]: ...

    def set_customer_active(self, actor: Any, customer_id: str, *, active: bool,
                            expected_version: int | None) -> tuple[Any, Any]: ...

    def customer_statement(self, actor: Any, customer_id: str, *, as_of: date | None) -> Any: ...

    def create_quote(self, actor: Any, *, quote_id: str | None, customer_id: str,
                     valid_until: date, lines: Any, currency: str | None,
                     quote_date: date | None) -> Any: ...

    def get_quote(self, actor: Any, quote_id: str) -> Any: ...

    def quote_action(self, actor: Any, quote_id: str, action: str) -> Any: ...

    def create_order(self, actor: Any, *, order_id: str | None, customer_id: str, lines: Any,
                     currency: str | None, order_date: date | None) -> Any: ...

    def create_order_from_quote(self, actor: Any, quote_id: str, *, order_id: str | None,
                                order_date: date | None) -> Any: ...

    def get_order(self, actor: Any, order_id: str) -> Any: ...

    def update_order_lines(self, actor: Any, order_id: str, lines: Any) -> Any: ...

    def set_order_deposit(self, actor: Any, order_id: str, *, percent: str | None,
                          amount: str | None) -> Any: ...

    def order_action(self, actor: Any, order_id: str, action: str) -> Any: ...

    def create_draft_invoice(self, actor: Any, *, invoice_id: str | None, customer_id: str,
                             due_date: date, lines: Any, currency: str | None,
                             invoice_date: date | None) -> tuple[Any, Any]: ...

    def invoice_from_order(self, actor: Any, order_id: str, *, quantities: Any,
                           invoice_date: date | None, due_date: date | None) -> tuple[Any, Any]: ...

    def delete_draft_invoice(self, actor: Any, invoice_id: str, *,
                             expected_version: int | None) -> None: ...

    def issue_invoice(self, actor: Any, invoice_id: str) -> tuple[Any, Any]: ...

    def credit_invoice(self, actor: Any, invoice_id: str, *, reason: str, lines: Any,
                       credit_date: date | None) -> Any: ...

    def cancel_invoice(self, actor: Any, invoice_id: str, *, reason: str) -> Any: ...

    def invoice_view(self, actor: Any, invoice_id: str, *, as_of: date | None) -> Any: ...

    def record_payment(self, actor: Any, *, payment_id: str | None, customer_id: str, amount: str,
                       currency: str, method: str, payment_date: date | None,
                       reference: str | None, allocations: Any) -> tuple[Any, Any]: ...

    def allocate_payment(self, actor: Any, payment_id: str, *, invoice_id: str, amount: str,
                         allocated_at: date | None,
                         expected_version: int | None) -> tuple[Any, Any]: ...

    def cancel_payment(self, actor: Any, payment_id: str, *,
                       expected_version: int | None) -> tuple[Any, Any]: ...

    def invoice_pdf(self, actor: Any, invoice_id: str, *, as_of: date | None) -> Any: ...

    def quote_pdf(self, actor: Any, quote_id: str) -> Any: ...

    def invoice_summaries(self, actor: Any, ids: Any, *, as_of: date | None) -> list[Any]: ...

    def tax_groups(self, actor: Any) -> list[Any]: ...

    def invoices_csv(self, actor: Any, *, customer_id: str | None, status: str | None,
                     invoice_type: str | None, unpaid_only: bool, date_from: date | None,
                     date_to: date | None, as_of: date | None) -> str: ...


def sales_api(access: Access) -> SalesApiPort:
    """Facade Ventes de l'entreprise de la session ; 404 `module_unavailable` si le module est inactif."""
    module = access.tenant.module("ventes")
    api = getattr(module, "api", None)
    if api is None:
        raise ApiError(503, "module_unavailable", "Le module Ventes n'est pas pret pour cette entreprise.")
    return cast("SalesApiPort", api)


# ---------------------------------------------------------------------- corps de requete
class _Body(BaseModel):
    """Base : champs inconnus refuses (donc jamais d'`entreprise_id`), espaces de bordure retires."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Currency3 = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Text200 = Annotated[str, Field(min_length=1, max_length=200)]


class ContactIn(_Body):
    name: Text200
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=64)
    role: str | None = Field(None, max_length=100)


class CustomerCreate(_Body):
    id: str | None = None
    name: Text200
    nif: str | None = Field(None, max_length=64)
    rccm: str | None = Field(None, max_length=128)
    address: str | None = Field(None, max_length=1000)
    contacts: list[ContactIn] = Field(default_factory=list, max_length=200)
    payment_terms_days: int | None = Field(None, ge=0, le=3650)
    payment_terms_label: str | None = Field(None, max_length=128)
    preferred_currency: Currency3 | None = None


class CustomerUpdate(_Body):
    name: Text200 | None = None
    nif: str | None = Field(None, max_length=64)
    rccm: str | None = Field(None, max_length=128)
    address: str | None = Field(None, max_length=1000)
    contacts: list[ContactIn] | None = Field(None, max_length=200)
    payment_terms_days: int | None = Field(None, ge=0, le=3650)
    payment_terms_label: str | None = Field(None, max_length=128)
    preferred_currency: Currency3 | None = None


class LineIn(_Body):
    item_code: str | None = Field(None, max_length=64)
    designation: str | None = Field(None, max_length=255)
    quantity: str = "1"
    unit_price_ht: str | None = None
    discount_percent: str = "0"
    tax_group: str | None = Field(None, max_length=16)


Lines = Annotated[list[LineIn], Field(min_length=1, max_length=200)]


class QuoteCreate(_Body):
    id: str | None = None
    customer_id: str = Field(min_length=1, max_length=64)
    valid_until: date
    lines: Lines
    currency: Currency3 | None = None
    quote_date: date | None = None


class OrderCreate(_Body):
    id: str | None = None
    customer_id: str = Field(min_length=1, max_length=64)
    lines: Lines
    currency: Currency3 | None = None
    order_date: date | None = None


class OrderFromQuote(_Body):
    id: str | None = None
    order_date: date | None = None


class OrderLinesIn(_Body):
    lines: Lines


class DepositIn(_Body):
    percent: str | None = None
    amount: str | None = None


class DraftInvoiceCreate(_Body):
    id: str | None = None
    customer_id: str = Field(min_length=1, max_length=64)
    due_date: date
    lines: Lines
    currency: Currency3 | None = None
    invoice_date: date | None = None


class InvoiceFromOrder(_Body):
    quantities: dict[str, str] | None = Field(None, max_length=200)
    invoice_date: date | None = None
    due_date: date | None = None


class ReasonIn(_Body):
    reason: str = Field(min_length=1, max_length=500)


class CreditNoteIn(_Body):
    reason: str = Field(min_length=1, max_length=500)
    lines: Lines | None = None
    credit_date: date | None = None


class AllocationIn(_Body):
    invoice_id: str = Field(min_length=1, max_length=64)
    amount: str


class PaymentCreate(_Body):
    id: str | None = None
    customer_id: str = Field(min_length=1, max_length=64)
    amount: str
    currency: Currency3
    method: str = Field(min_length=1, max_length=32)
    payment_date: date | None = None
    reference: str | None = Field(None, max_length=100)
    allocations: list[AllocationIn] = Field(default_factory=list, max_length=50)


class AllocateIn(_Body):
    invoice_id: str = Field(min_length=1, max_length=64)
    amount: str
    allocated_at: date | None = None


# ---------------------------------------------------------------------- utilitaires
def _client_id(raw: str | None, field: str = "id") -> str | None:
    return parse_client_uuid(raw, field_name=field) if raw else None


def _headers(version: int | None = None, location: str | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if version is not None:
        headers["ETag"] = etag_for(version)
    if location:
        headers["Location"] = location
    return headers


def _expected(request: Request, *, required: bool) -> int | None:
    return parse_if_match(request.headers.get("If-Match"), required=required)


def _no_if_match(request: Request) -> None:
    """Refuse If-Match la ou le service ne garde pas la version : aucune garantie n'est simulee."""
    if request.headers.get("If-Match") is not None:
        raise ApiError(
            400,
            "if_match_unsupported",
            "If-Match n'est pas pris en charge sur cette ressource (pas de controle de version).",
        )


def _run(
    access: Access,
    services: ApiServices,
    idem: IdempotencyRequest,
    operation: Callable[[], StoredResponse],
) -> Response:
    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=operation,
    )


def _listing(
    request: Request,
    access: Access,
    services: ApiServices,
    resource: str,
    serialize: Callable[[Any], Any] = jsonable,
) -> dict[str, Any]:
    port = sales_api(access).list_port(resource)
    query = parse_list_query(request.query_params.multi_items(), port.fields())
    return paginate(
        port,
        query,
        codec=CursorCodec(services.cursor_key),
        entreprise_id=access.tenant.entreprise_id,
        serialize=serialize,
    )


def _detail(access: Access, resource: str, entity_id: str) -> Response:
    entity, meta = sales_api(access).get_versioned(resource, entity_id)
    return JSONResponse(content=jsonable(entity), headers=_headers(meta.version))


def _unpaid_json(entity: Any) -> dict[str, Any]:
    data = cast("dict[str, Any]", jsonable(entity))
    return {"id": entity.invoice.id, **data}


def _statement_json(statement: Any) -> dict[str, Any]:
    """Releve client : les devises (enum) sont des cles ; on les ecrit par leur code (`USD`)."""
    data = cast("dict[str, Any]", jsonable(statement))
    data["totals"] = {
        getattr(currency, "value", str(currency)): jsonable(total)
        for currency, total in statement.totals.items()
    }
    return data


def _file(content: bytes | str, media_type: str, filename: str) -> Response:
    safe = _UNSAFE_FILENAME.sub("_", filename)[:120] or "document"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"'},
    )


def _pdf(access: Access, produce: Callable[[SalesApiPort], Any]) -> Response:
    try:
        doc = produce(sales_api(access))
    except ExternalServiceError as exc:
        if exc.code == "pdf_unavailable":
            raise ApiError(503, "pdf_unavailable", "Le rendu PDF n'est pas disponible sur ce serveur.") from exc
        raise
    return _file(doc.content, "application/pdf", f"{doc.kind}-{doc.number}.pdf")


def _lines(body_lines: list[LineIn]) -> list[dict[str, str | None]]:
    return [line.model_dump() for line in body_lines]


router = APIRouter(tags=["Ventes"])
ServicesDep = Annotated[ApiServices, Depends(get_services)]


# ====================================================================== clients
@router.get("/customers", response_model=None, responses=contract(CustomerPage, errors=LISTING))
def list_customers(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "customers")


@router.get("/customers/{customer_id}", responses=contract(CustomerOut, etag=True))
def get_customer(customer_id: Id, access: Annotated[Access, Depends(VIEW)]) -> Response:
    return _detail(access, "customers", customer_id)


@router.get("/customers/{customer_id}/statement", responses=contract(CustomerStatementOut))
def customer_statement(
    customer_id: Id,
    access: Annotated[Access, Depends(VIEW)],
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    sales_api(access).get_versioned("customers", customer_id)  # 404 avant tout calcul
    statement = sales_api(access).customer_statement(access.user, customer_id, as_of=as_of)
    return JSONResponse(content=_statement_json(statement))


@router.post(
    "/customers",
    status_code=201,
    responses=contract(CustomerOut, status=201, etag=True, location=True, errors=CONFLICT),
)
def create_customer(
    body: CustomerCreate,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    customer_id = _client_id(body.id)

    def operation() -> StoredResponse:
        customer, meta = sales_api(access).create_customer(
            access.user,
            customer_id=customer_id,
            name=body.name,
            nif=body.nif,
            rccm=body.rccm,
            address=body.address,
            contacts=[c.model_dump() for c in body.contacts],
            payment_terms_days=body.payment_terms_days,
            payment_terms_label=body.payment_terms_label,
            preferred_currency=body.preferred_currency,
        )
        return StoredResponse(
            201, jsonable(customer), _headers(meta.version, f"{API_BASE}/customers/{customer.id}")
        )

    return _run(access, services, idem, operation)


@router.patch(
    "/customers/{customer_id}",
    responses=contract(CustomerOut, etag=True, errors=IF_MATCH_REQUIRED),
)
def update_customer(
    customer_id: Id,
    body: CustomerUpdate,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
) -> Response:
    expected = _expected(request, required=True)
    customer, meta = sales_api(access).update_customer(
        access.user,
        customer_id,
        expected_version=expected,
        name=body.name,
        nif=body.nif,
        rccm=body.rccm,
        address=body.address,
        contacts=[c.model_dump() for c in body.contacts] if body.contacts is not None else None,
        payment_terms_days=body.payment_terms_days,
        payment_terms_label=body.payment_terms_label,
        preferred_currency=body.preferred_currency,
    )
    return JSONResponse(content=jsonable(customer), headers=_headers(meta.version))


@router.post(
    "/customers/{customer_id}/deactivate",
    responses=contract(CustomerOut, etag=True, errors=IF_MATCH_REQUIRED),
)
def deactivate_customer(
    customer_id: Id, request: Request, access: Annotated[Access, Depends(ADMIN)]
) -> Response:
    expected = _expected(request, required=True)
    customer, meta = sales_api(access).set_customer_active(
        access.user, customer_id, active=False, expected_version=expected
    )
    return JSONResponse(content=jsonable(customer), headers=_headers(meta.version))


@router.post(
    "/customers/{customer_id}/reactivate",
    responses=contract(CustomerOut, etag=True, errors=IF_MATCH_REQUIRED),
)
def reactivate_customer(
    customer_id: Id, request: Request, access: Annotated[Access, Depends(ADMIN)]
) -> Response:
    expected = _expected(request, required=True)
    customer, meta = sales_api(access).set_customer_active(
        access.user, customer_id, active=True, expected_version=expected
    )
    return JSONResponse(content=jsonable(customer), headers=_headers(meta.version))


# ====================================================================== devis
@router.get("/quotes", response_model=None, responses=contract(QuotePage, errors=LISTING))
def list_quotes(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "quotes")


@router.get("/quotes/{quote_id}", responses=contract(QuoteOut, etag=True))
def get_quote(quote_id: Id, access: Annotated[Access, Depends(VIEW)]) -> Response:
    return _detail(access, "quotes", quote_id)


@router.get(
    "/quotes/{quote_id}/pdf",
    response_class=Response,
    responses=file_contract("application/pdf", description="Devis au format PDF."),
)
def quote_pdf(quote_id: Id, access: Annotated[Access, Depends(VIEW)]) -> Response:
    sales_api(access).get_versioned("quotes", quote_id)
    return _pdf(access, lambda api: api.quote_pdf(access.user, quote_id))


@router.post(
    "/quotes",
    status_code=201,
    responses=contract(QuoteOut, status=201, location=True, errors=CONFLICT),
)
def create_quote(
    body: QuoteCreate,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    _no_if_match(request)
    quote_id = _client_id(body.id)

    def operation() -> StoredResponse:
        quote = sales_api(access).create_quote(
            access.user,
            quote_id=quote_id,
            customer_id=body.customer_id,
            valid_until=body.valid_until,
            lines=_lines(body.lines),
            currency=body.currency,
            quote_date=body.quote_date,
        )
        return StoredResponse(201, jsonable(quote), _headers(location=f"{API_BASE}/quotes/{quote.id}"))

    return _run(access, services, idem, operation)


def _quote_action(action: str) -> Callable[..., Response]:
    def handler(
        quote_id: Id,
        request: Request,
        access: Annotated[Access, Depends(CREATE)],
        services: ServicesDep,
        idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
    ) -> Response:
        _no_if_match(request)
        sales_api(access).get_versioned("quotes", quote_id)

        def operation() -> StoredResponse:
            quote = sales_api(access).quote_action(access.user, quote_id, action)
            return StoredResponse(200, jsonable(quote), {})

        return _run(access, services, idem, operation)

    handler.__name__ = f"{action}_quote"
    return handler


for _action in ("send", "accept", "reject"):
    router.add_api_route(
        f"/quotes/{{quote_id}}/{_action}",
        _quote_action(_action),
        methods=["POST"],
        responses=contract(QuoteOut, errors=CONFLICT),
    )


@router.post(
    "/quotes/{quote_id}/order",
    status_code=201,
    responses=contract(OrderOut, status=201, location=True, errors=CONFLICT),
)
def create_order_from_quote(
    quote_id: Id,
    body: OrderFromQuote,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
) -> Response:
    _no_if_match(request)
    sales_api(access).get_versioned("quotes", quote_id)
    order_id = _client_id(body.id)

    def operation() -> StoredResponse:
        order = sales_api(access).create_order_from_quote(
            access.user, quote_id, order_id=order_id, order_date=body.order_date
        )
        return StoredResponse(201, jsonable(order), _headers(location=f"{API_BASE}/orders/{order.id}"))

    return _run(access, services, idem, operation)


# ====================================================================== commandes
@router.get("/orders", response_model=None, responses=contract(OrderPage, errors=LISTING))
def list_orders(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "orders")


@router.get("/orders/{order_id}", responses=contract(OrderOut, etag=True))
def get_order(order_id: Id, access: Annotated[Access, Depends(VIEW)]) -> Response:
    return _detail(access, "orders", order_id)


@router.post(
    "/orders",
    status_code=201,
    responses=contract(OrderOut, status=201, location=True, errors=CONFLICT),
)
def create_order(
    body: OrderCreate,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    _no_if_match(request)
    order_id = _client_id(body.id)

    def operation() -> StoredResponse:
        order = sales_api(access).create_order(
            access.user,
            order_id=order_id,
            customer_id=body.customer_id,
            lines=_lines(body.lines),
            currency=body.currency,
            order_date=body.order_date,
        )
        return StoredResponse(201, jsonable(order), _headers(location=f"{API_BASE}/orders/{order.id}"))

    return _run(access, services, idem, operation)


@router.put("/orders/{order_id}/lines", responses=contract(OrderOut, errors=CONFLICT))
def update_order_lines(
    order_id: Id, body: OrderLinesIn, request: Request, access: Annotated[Access, Depends(CREATE)]
) -> Response:
    _no_if_match(request)
    sales_api(access).get_versioned("orders", order_id)
    order = sales_api(access).update_order_lines(access.user, order_id, _lines(body.lines))
    return JSONResponse(content=jsonable(order))


@router.put("/orders/{order_id}/deposit", responses=contract(OrderOut, errors=CONFLICT))
def set_order_deposit(
    order_id: Id, body: DepositIn, request: Request, access: Annotated[Access, Depends(CREATE)]
) -> Response:
    _no_if_match(request)
    sales_api(access).get_versioned("orders", order_id)
    order = sales_api(access).set_order_deposit(
        access.user, order_id, percent=body.percent, amount=body.amount
    )
    return JSONResponse(content=jsonable(order))


def _order_action(action: str) -> Callable[..., Response]:
    def handler(
        order_id: Id,
        request: Request,
        access: Annotated[Access, Depends(CONFIRM)],
        services: ServicesDep,
        idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
    ) -> Response:
        _no_if_match(request)
        sales_api(access).get_versioned("orders", order_id)

        def operation() -> StoredResponse:
            order = sales_api(access).order_action(access.user, order_id, action)
            return StoredResponse(200, jsonable(order), {})

        return _run(access, services, idem, operation)

    handler.__name__ = f"{action}_order"
    return handler


for _action in ("confirm", "cancel"):
    router.add_api_route(
        f"/orders/{{order_id}}/{_action}",
        _order_action(_action),
        methods=["POST"],
        responses=contract(OrderOut, errors=CONFLICT),
    )


@router.post(
    "/orders/{order_id}/invoice",
    status_code=201,
    responses=contract(InvoiceOut, status=201, etag=True, location=True, errors=CONFLICT),
)
def invoice_order(
    order_id: Id,
    body: InvoiceFromOrder,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
) -> Response:
    _no_if_match(request)
    sales_api(access).get_versioned("orders", order_id)

    def operation() -> StoredResponse:
        invoice, meta = sales_api(access).invoice_from_order(
            access.user,
            order_id,
            quantities=body.quantities,
            invoice_date=body.invoice_date,
            due_date=body.due_date,
        )
        return StoredResponse(
            201, jsonable(invoice), _headers(meta.version, f"{API_BASE}/invoices/{invoice.id}")
        )

    return _run(access, services, idem, operation)


# ====================================================================== factures
@router.get("/invoices", response_model=None, responses=contract(InvoicePage, errors=LISTING))
def list_invoices(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "invoices")


@router.get(
    "/invoices/export.csv",
    response_class=Response,
    responses=file_contract(
        "text/csv", description="Factures au format CSV (UTF-8, séparateur « ; »)."
    ),
)
def export_invoices_csv(
    access: Annotated[Access, Depends(VIEW)],
    customer_id: Annotated[str | None, Query(max_length=64)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    invoice_type: Annotated[str | None, Query(max_length=16)] = None,
    unpaid_only: Annotated[bool, Query()] = False,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    content = sales_api(access).invoices_csv(
        access.user,
        customer_id=customer_id,
        status=status,
        invoice_type=invoice_type,
        unpaid_only=unpaid_only,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of,
    )
    return _file(content, "text/csv; charset=utf-8", "factures.csv")


@router.get(
    "/invoices/export.xlsx",
    response_class=Response,
    responses=file_contract(
        xlsx_export.XLSX_MEDIA_TYPE,
        description="Factures au format Excel (.xlsx) : mêmes colonnes et mêmes filtres que export.csv, "
        "montants numériques, dates typées, texte jamais interprété comme formule.",
    ),
)
def export_invoices_xlsx(
    access: Annotated[Access, Depends(VIEW)],
    customer_id: Annotated[str | None, Query(max_length=64)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    invoice_type: Annotated[str | None, Query(max_length=16)] = None,
    unpaid_only: Annotated[bool, Query()] = False,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    if not xlsx_export.is_available():
        raise ApiError(503, "xlsx_unavailable", "L'export Excel n'est pas disponible sur ce serveur.")
    csv_text = sales_api(access).invoices_csv(
        access.user,
        customer_id=customer_id,
        status=status,
        invoice_type=invoice_type,
        unpaid_only=unpaid_only,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of,
    )
    try:
        content = invoices_workbook(csv_text)
    except xlsx_export.XlsxUnavailableError as exc:
        raise ApiError(503, "xlsx_unavailable", "L'export Excel n'est pas disponible sur ce serveur.") from exc
    except xlsx_export.XlsxTooLargeError as exc:
        raise ApiError(422, "xlsx_too_large", str(exc)) from exc
    return _file(content, xlsx_export.XLSX_MEDIA_TYPE, "factures.xlsx")


@router.get("/invoices/{invoice_id}", responses=contract(InvoiceViewOut, etag=True))
def get_invoice(
    invoice_id: Id,
    access: Annotated[Access, Depends(VIEW)],
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    api = sales_api(access)
    _, meta = api.get_versioned("invoices", invoice_id)  # version lue AVANT la vue : ETag prudent
    view = api.invoice_view(access.user, invoice_id, as_of=as_of)
    return JSONResponse(content=jsonable(view), headers=_headers(meta.version))


@router.get(
    "/invoices/{invoice_id}/pdf",
    response_class=Response,
    responses=file_contract(
        "application/pdf", description="Facture ou avoir émis au format PDF.", errors=(409,)
    ),
)
def invoice_pdf(
    invoice_id: Id,
    access: Annotated[Access, Depends(VIEW)],
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    return _pdf(access, lambda api: api.invoice_pdf(access.user, invoice_id, as_of=as_of))


@router.post(
    "/invoices",
    status_code=201,
    responses=contract(InvoiceOut, status=201, etag=True, location=True, errors=CONFLICT),
)
def create_draft_invoice(
    body: DraftInvoiceCreate,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    invoice_id = _client_id(body.id)

    def operation() -> StoredResponse:
        invoice, meta = sales_api(access).create_draft_invoice(
            access.user,
            invoice_id=invoice_id,
            customer_id=body.customer_id,
            due_date=body.due_date,
            lines=_lines(body.lines),
            currency=body.currency,
            invoice_date=body.invoice_date,
        )
        return StoredResponse(
            201, jsonable(invoice), _headers(meta.version, f"{API_BASE}/invoices/{invoice.id}")
        )

    return _run(access, services, idem, operation)


@router.delete(
    "/invoices/{invoice_id}",
    status_code=204,
    responses=contract(None, status=204, errors=IF_MATCH_OPTIONAL),
)
def delete_draft_invoice(
    invoice_id: Id, request: Request, access: Annotated[Access, Depends(CREATE)]
) -> Response:
    expected = _expected(request, required=False)
    sales_api(access).delete_draft_invoice(access.user, invoice_id, expected_version=expected)
    return Response(status_code=204)


@router.post(
    "/invoices/{invoice_id}/issue",
    responses=contract(InvoiceOut, etag=True, errors=CONFLICT),
)
def issue_invoice(
    invoice_id: Id,
    request: Request,
    access: Annotated[Access, Depends(CONFIRM)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    _no_if_match(request)

    def operation() -> StoredResponse:
        sales = sales_api(access)
        with approval_guard(access, services, sales, "ventes.invoice.issue", invoice_id):
            invoice, meta = sales.issue_invoice(access.user, invoice_id)
        return StoredResponse(200, jsonable(invoice), _headers(meta.version))

    return _run(access, services, idem, operation)


@router.post(
    "/invoices/{invoice_id}/cancel", responses=contract(InvoiceOut, errors=CONFLICT)
)
def cancel_invoice(
    invoice_id: Id,
    body: ReasonIn,
    request: Request,
    access: Annotated[Access, Depends(ADMIN)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    _no_if_match(request)

    def operation() -> StoredResponse:
        sales = sales_api(access)
        with approval_guard(
            access, services, sales, "ventes.invoice.cancel", invoice_id, body.model_dump(mode="json")
        ):
            note = sales.cancel_invoice(access.user, invoice_id, reason=body.reason)
        return StoredResponse(200, jsonable(note), {})

    return _run(access, services, idem, operation)


@router.post(
    "/invoices/{invoice_id}/credit-notes",
    status_code=201,
    responses=contract(InvoiceOut, status=201, location=True, errors=CONFLICT),
)
def credit_invoice(
    invoice_id: Id,
    body: CreditNoteIn,
    request: Request,
    access: Annotated[Access, Depends(ADMIN)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
) -> Response:
    _no_if_match(request)

    def operation() -> StoredResponse:
        sales = sales_api(access)
        with approval_guard(
            access, services, sales, "ventes.invoice.credit", invoice_id, body.model_dump(mode="json")
        ):
            note = sales.credit_invoice(
                access.user,
                invoice_id,
                reason=body.reason,
                lines=_lines(body.lines) if body.lines is not None else None,
                credit_date=body.credit_date,
            )
        return StoredResponse(201, jsonable(note), _headers(location=f"{API_BASE}/invoices/{note.id}"))

    return _run(access, services, idem, operation)


# ====================================================================== paiements
@router.get("/payments", response_model=None, responses=contract(PaymentPage, errors=LISTING))
def list_payments(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "payments")


@router.get("/payments/{payment_id}", responses=contract(PaymentOut, etag=True))
def get_payment(payment_id: Id, access: Annotated[Access, Depends(VIEW)]) -> Response:
    return _detail(access, "payments", payment_id)


@router.post(
    "/payments",
    status_code=201,
    responses=contract(PaymentOut, status=201, etag=True, location=True, errors=CONFLICT),
)
def create_payment(
    body: PaymentCreate,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
) -> Response:
    payment_id = _client_id(body.id)

    def operation() -> StoredResponse:
        payment, meta = sales_api(access).record_payment(
            access.user,
            payment_id=payment_id,
            customer_id=body.customer_id,
            amount=body.amount,
            currency=body.currency,
            method=body.method,
            payment_date=body.payment_date,
            reference=body.reference,
            allocations=[(a.invoice_id, a.amount) for a in body.allocations],
        )
        mirror_sales_payment(access, str(payment.id))
        return StoredResponse(
            201, jsonable(payment), _headers(meta.version, f"{API_BASE}/payments/{payment.id}")
        )

    return _run(access, services, idem, operation)


@router.post(
    "/payments/{payment_id}/allocations",
    responses=contract(PaymentOut, etag=True, errors=(*IF_MATCH_REQUIRED, 409)),
)
def allocate_payment(
    payment_id: Id,
    body: AllocateIn,
    request: Request,
    access: Annotated[Access, Depends(CREATE)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    expected = _expected(request, required=True)

    def operation() -> StoredResponse:
        payment, meta = sales_api(access).allocate_payment(
            access.user,
            payment_id,
            invoice_id=body.invoice_id,
            amount=body.amount,
            allocated_at=body.allocated_at,
            expected_version=expected,
        )
        return StoredResponse(200, jsonable(payment), _headers(meta.version))

    return _run(access, services, idem, operation)


@router.post(
    "/payments/{payment_id}/cancel",
    responses=contract(PaymentOut, etag=True, errors=(*IF_MATCH_REQUIRED, 409)),
)
def cancel_payment(
    payment_id: Id,
    request: Request,
    access: Annotated[Access, Depends(ADMIN)],
    services: ServicesDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> Response:
    expected = _expected(request, required=True)

    def operation() -> StoredResponse:
        sales = sales_api(access)
        with approval_guard(access, services, sales, "ventes.payment.cancel", payment_id):
            payment, meta = sales.cancel_payment(
                access.user, payment_id, expected_version=expected
            )
        mirror_sales_payment(access, payment_id)
        return StoredResponse(200, jsonable(payment), _headers(meta.version))

    return _run(access, services, idem, operation)


# ====================================================================== résumés et taxes (E4a)
MAX_SUMMARY_IDS = 50


@router.get("/invoice-summaries", responses=contract(InvoiceSummaryList))
def invoice_summaries(
    access: Annotated[Access, Depends(VIEW)],
    ids: Annotated[list[str] | None, Query(alias="id")] = None,
    as_of: Annotated[date | None, Query()] = None,
) -> Response:
    unique = list(dict.fromkeys(ids or []))
    if not 1 <= len(unique) <= MAX_SUMMARY_IDS or any(not 1 <= len(i) <= 64 for i in unique):
        raise ApiError(422, "invalid_query", "Indiquez de 1 à 50 identifiants de 64 caractères au plus.")
    items = sales_api(access).invoice_summaries(access.user, unique, as_of=as_of)
    return JSONResponse(content={"items": [jsonable(item) for item in items]})


@router.get("/tax-groups", responses=contract(TaxGroupList))
def tax_groups(access: Annotated[Access, Depends(VIEW)]) -> Response:
    items = sales_api(access).tax_groups(access.user)
    return JSONResponse(content={"items": [jsonable(item) for item in items]})


# ====================================================================== impayes
@router.get(
    "/unpaid-invoices",
    response_model=None,
    responses=contract(UnpaidInvoicePage, errors=LISTING),
)
def list_unpaid_invoices(
    request: Request, access: Annotated[Access, Depends(VIEW)], services: ServicesDep
) -> dict[str, Any]:
    return _listing(request, access, services, "unpaid", serialize=_unpaid_json)
