"""Monde de test D3 pour Ventes : module reel sur SQLite ou PostgreSQL (schema isole), acteur complet."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.engine import Engine

from vorpal.core import (
    AppConfig,
    AppContext,
    AuditLog,
    AuthorizationService,
    Currency,
    EventBus,
    InMemoryEventStore,
    ModuleRegistry,
    Money,
    ServiceRegistry,
    User,
)
from vorpal.modules.ventes.domain.invoices import InvoiceLine
from vorpal.modules.ventes.domain.payments import PaymentMethod
from vorpal.modules.ventes.module import VentesModule
from vorpal.modules.ventes.ports.queries import SalesQueries
from vorpal.modules.ventes.services.classic_invoicing import ClassicInvoicingService
from vorpal.modules.ventes.services.customers import CustomerService
from vorpal.modules.ventes.services.invoices import InvoiceService

NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)
ALL = frozenset({"ventes.view", "ventes.create", "ventes.confirm", "ventes.admin"})


def pg_url() -> str | None:
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    return url.replace("postgresql://", "postgresql+psycopg://", 1) if url else None


@dataclass
class World:
    ventes: VentesModule
    engine: Engine
    actor: User
    dialect: str

    @property
    def cs(self) -> CustomerService:
        assert self.ventes.customer_service is not None
        return self.ventes.customer_service

    @property
    def inv(self) -> InvoiceService:
        assert self.ventes.invoice_service is not None
        return self.ventes.invoice_service

    @property
    def classic(self) -> ClassicInvoicingService:
        assert self.ventes.classic_service is not None
        return self.ventes.classic_service

    @property
    def q(self) -> SalesQueries:
        assert self.ventes.queries is not None
        return self.ventes.queries

    def customer(self, name: str = "Client", *, customer_id: str | None = None) -> str:
        assert self.ventes.customer_service is not None
        return self.ventes.customer_service.create_customer(self.actor, name=name, customer_id=customer_id).id

    def line(self, price: str = "10") -> InvoiceLine:
        return InvoiceLine(
            item_code=None, designation="Prestation", quantity=Decimal("1"),
            unit_price_ht=Money(Decimal(price), Currency.USD), discount_percent=Decimal("0"),
        )

    def draft(self, customer_id: str, *, invoice_id: str | None = None, invoice_date: date | None = None) -> str:
        assert self.ventes.invoice_service is not None
        return self.ventes.invoice_service.create_draft(
            self.actor, customer_id=customer_id, due_date=date(2027, 1, 31), lines=(self.line(),),
            invoice_date=invoice_date or date(2026, 12, 1), invoice_id=invoice_id,
        ).id

    def pay(self, customer_id: str, *, payment_id: str | None = None, reference: str | None = None) -> str:
        assert self.ventes.classic_service is not None
        return self.ventes.classic_service.record_payment(
            self.actor, customer_id=customer_id, amount=Money(Decimal("5"), Currency.USD),
            method=PaymentMethod.CASH, payment_id=payment_id, reference=reference,
        ).id


def start_world(engine: Engine, dialect: str) -> World:
    ctx = AppContext(
        event_bus=EventBus(store=InMemoryEventStore()), services=ServiceRegistry(),
        config=AppConfig(env="test", db_url=str(engine.url)), db=engine,
        audit=AuditLog(), authz=AuthorizationService(), clock=lambda: NOW,
    )
    ventes = VentesModule()
    registry = ModuleRegistry()
    registry.register(ventes)
    registry.start_all(ctx)
    return World(ventes, engine, User(id="U1", username="josh", direct_permissions=ALL), dialect)
