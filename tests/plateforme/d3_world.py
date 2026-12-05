"""Monde d'essai de la brique D3 : deux entreprises dont le module Ventes tourne reellement (C3), et des
routes d'essai gardees par les vraies dependances D2 qui utilisent pagination, filtres, idempotence, ETag."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from tests.plateforme.api_world import World
from vorpal.core import Currency, Money
from vorpal.modules.ventes.domain.invoices import InvoiceLine
from vorpal.modules.ventes.domain.payments import PaymentMethod
from vorpal.modules.ventes.module import VentesModule
from vorpal.modules.ventes.ports.versioning import MetaCapture
from vorpal.plateforme.api.concurrency import etag_for, parse_if_match
from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_permission
from vorpal.plateforme.api.encoding import iso_utc, jsonable, parse_client_uuid
from vorpal.plateforme.api.filters import parse_list_query
from vorpal.plateforme.api.idempotency import (
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
)
from vorpal.plateforme.api.pagination import CursorCodec, ListPort, paginate
from vorpal.plateforme.control.models import Entreprise

READ = require_permission("ventes.view")
CREATE = require_permission("ventes.create")
OPTIONAL_KEY = make_idempotency_dependency(required=False)
REQUIRED_KEY = make_idempotency_dependency(required=True)

SLOW_GATE = threading.Event()  # bloque l'operation de /slow tant qu'un test ne la libere pas
SLOW_ENTERED = threading.Event()


def ventes_of(access: Access) -> VentesModule:
    module = access.tenant.module("ventes")
    assert isinstance(module, VentesModule)
    return module


class CustomerIn(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=200)


class DraftIn(BaseModel):
    id: str | None = None
    customer_id: str
    invoice_date: date | None = None


class PaymentIn(BaseModel):
    id: str | None = None
    customer_id: str
    amount: str = "5"


def _meta_headers(version: int, location: str | None = None) -> dict[str, str]:
    headers = {"ETag": etag_for(version)}
    if location:
        headers["Location"] = location
    return headers


def d3_router() -> APIRouter:
    router = APIRouter(tags=["Essai D3"])

    def codec_of(services: ApiServices) -> CursorCodec:
        return CursorCodec(services.cursor_key)

    def listing(request: Request, access: Access, services: ApiServices, port: ListPort) -> dict[str, Any]:
        query = parse_list_query(request.query_params.multi_items(), port.fields())
        return paginate(
            port, query, codec=codec_of(services), entreprise_id=access.tenant.entreprise_id,
            serialize=lambda entity: jsonable(entity),
        )

    @router.get("/customers")
    def list_customers(
        request: Request, access: Annotated[Access, Depends(READ)], services: Annotated[ApiServices, Depends(get_services)]
    ) -> dict[str, Any]:
        queries = ventes_of(access).queries
        assert queries is not None
        return listing(request, access, services, queries.customers)

    @router.get("/invoices")
    def list_invoices(
        request: Request, access: Annotated[Access, Depends(READ)], services: Annotated[ApiServices, Depends(get_services)]
    ) -> dict[str, Any]:
        queries = ventes_of(access).queries
        assert queries is not None
        return listing(request, access, services, queries.invoices)

    @router.get("/payments")
    def list_payments(
        request: Request, access: Annotated[Access, Depends(READ)], services: Annotated[ApiServices, Depends(get_services)]
    ) -> dict[str, Any]:
        queries = ventes_of(access).queries
        assert queries is not None
        return listing(request, access, services, queries.payments)

    @router.get("/customers/{customer_id}")
    def get_customer(customer_id: str, access: Annotated[Access, Depends(READ)]) -> Response:
        queries = ventes_of(access).queries
        assert queries is not None
        found = queries.customers.get_versioned(customer_id)
        if found is None:
            return JSONResponse(status_code=404, content={"code": "not_found"})
        return JSONResponse(content=jsonable(found.entity), headers=_meta_headers(found.meta.version))

    @router.post("/customers", status_code=201)
    def create_customer(
        body: CustomerIn,
        access: Annotated[Access, Depends(CREATE)],
        services: Annotated[ApiServices, Depends(get_services)],
        idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
    ) -> Response:
        def operation() -> StoredResponse:
            service = ventes_of(access).customer_service
            assert service is not None
            cap = MetaCapture()
            customer = service.create_customer(
                access.user, name=body.name, customer_id=parse_client_uuid(body.id) if body.id else None, capture=cap
            )
            assert cap.meta is not None
            return StoredResponse(
                201, jsonable(customer), _meta_headers(cap.meta.version, f"/api/v1/customers/{customer.id}")
            )

        return idem.execute(
            IdempotencyStore(services.control_engine),
            entreprise_id=access.tenant.entreprise_id,
            user_id=access.principal.utilisateur_id,
            operation=operation,
        )

    @router.put("/customers/{customer_id}")
    def rename_customer(
        customer_id: str, body: CustomerIn, request: Request, access: Annotated[Access, Depends(CREATE)]
    ) -> Response:
        expected = parse_if_match(request.headers.get("If-Match"), required=True)
        service = ventes_of(access).customer_service
        assert service is not None
        cap = MetaCapture()
        customer = service.update_customer(access.user, customer_id, name=body.name, expected_version=expected, capture=cap)
        assert cap.meta is not None
        return JSONResponse(content=jsonable(customer), headers=_meta_headers(cap.meta.version))

    @router.post("/invoices", status_code=201)
    def create_draft(
        body: DraftIn,
        access: Annotated[Access, Depends(CREATE)],
        services: Annotated[ApiServices, Depends(get_services)],
        idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
    ) -> Response:
        def operation() -> StoredResponse:
            service = ventes_of(access).invoice_service
            assert service is not None
            cap = MetaCapture()
            invoice = service.create_draft(
                access.user, customer_id=body.customer_id, due_date=date(2027, 1, 31), invoice_date=body.invoice_date,
                lines=(InvoiceLine(item_code=None, designation="x", quantity=Decimal("1"),
                                   unit_price_ht=Money(Decimal("10"), Currency.USD), discount_percent=Decimal("0")),),
                invoice_id=parse_client_uuid(body.id) if body.id else None, capture=cap,
            )
            assert cap.meta is not None
            return StoredResponse(201, jsonable(invoice), _meta_headers(cap.meta.version))

        return idem.execute(
            IdempotencyStore(services.control_engine), entreprise_id=access.tenant.entreprise_id,
            user_id=access.principal.utilisateur_id, operation=operation,
        )

    @router.delete("/invoices/{invoice_id}", status_code=204)
    def delete_draft(invoice_id: str, request: Request, access: Annotated[Access, Depends(CREATE)]) -> Response:
        expected = parse_if_match(request.headers.get("If-Match"), required=False)
        service = ventes_of(access).invoice_service
        assert service is not None
        service.delete_draft(access.user, invoice_id, expected_version=expected)
        return Response(status_code=204)

    @router.post("/payments", status_code=201)
    def create_payment(
        body: PaymentIn,
        access: Annotated[Access, Depends(CREATE)],
        services: Annotated[ApiServices, Depends(get_services)],
        idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
    ) -> Response:
        def operation() -> StoredResponse:
            service = ventes_of(access).classic_service
            assert service is not None
            cap = MetaCapture()
            payment = service.record_payment(
                access.user, customer_id=body.customer_id, amount=Money(Decimal(body.amount), Currency.USD),
                method=PaymentMethod.CASH, payment_id=parse_client_uuid(body.id) if body.id else None, capture=cap,
            )
            assert cap.meta is not None
            return StoredResponse(201, jsonable(payment), _meta_headers(cap.meta.version))

        return idem.execute(
            IdempotencyStore(services.control_engine), entreprise_id=access.tenant.entreprise_id,
            user_id=access.principal.utilisateur_id, operation=operation,
        )

    @router.post("/slow", status_code=201)
    def slow(
        access: Annotated[Access, Depends(CREATE)],
        services: Annotated[ApiServices, Depends(get_services)],
        idem: Annotated[IdempotencyRequest, Depends(REQUIRED_KEY)],
    ) -> Response:
        """Operation bloquee par un evenement : sert a tester deux requetes simultanees de meme cle."""

        def operation() -> StoredResponse:
            SLOW_ENTERED.set()
            SLOW_GATE.wait(timeout=10)
            return StoredResponse(201, {"done": True, "at": iso_utc(datetime.now(UTC))}, {})

        return idem.execute(
            IdempotencyStore(services.control_engine), entreprise_id=access.tenant.entreprise_id,
            user_id=access.principal.utilisateur_id, operation=operation,
        )

    return router


def activate_sales(world: World) -> None:
    """Active le module Ventes pour acme et beta (puis reconstruit leur contexte)."""
    with Session(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["ventes"]
        db.commit()
    world.runtime.invalidate(world.company_a)
    world.runtime.invalidate(world.company_b)


@pytest.fixture
def reset_slow() -> Callable[[], None]:
    SLOW_GATE.clear()
    SLOW_ENTERED.clear()
    return SLOW_GATE.set
