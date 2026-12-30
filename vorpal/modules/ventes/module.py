"""Point d'assemblage (composition root) du module Ventes."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.context import AppContext
from vorpal.core.contracts.events import INVOICE_CERTIFIED, INVOICE_REJECTED
from vorpal.core.db import SchemaMigrationManager
from vorpal.core.module import BaseModule, ModuleManifest
from vorpal.modules.ventes.adapters.events import EventBusSalesPublisher
from vorpal.modules.ventes.adapters.persistence.import_reader import CustomerImportReader
from vorpal.modules.ventes.adapters.persistence.import_writer import CustomerImportWriterFactory
from vorpal.modules.ventes.adapters.persistence.migrations import MIGRATIONS
from vorpal.modules.ventes.adapters.persistence.queries import (
    build_document_queries,
    build_sales_queries,
    build_unpaid_queries,
)
from vorpal.modules.ventes.adapters.persistence.unit_of_work import SqlSalesUnitOfWork
from vorpal.modules.ventes.api_facade import SalesApi
from vorpal.modules.ventes.manifest import VENTES_MANIFEST
from vorpal.modules.ventes.ports.queries import DocumentQueries, SalesQueries, UnpaidQueries
from vorpal.modules.ventes.ports.unit_of_work import SalesUnitOfWork
from vorpal.modules.ventes.services.certification_results import CertificationResultHandlers
from vorpal.modules.ventes.services.classic_invoicing import ClassicInvoicingService
from vorpal.modules.ventes.services.common import ServiceDependencies
from vorpal.modules.ventes.services.customers import CustomerService
from vorpal.modules.ventes.services.invoice_queries import InvoiceQueryService
from vorpal.modules.ventes.services.invoices import InvoiceService
from vorpal.modules.ventes.services.orders import OrderService
from vorpal.modules.ventes.services.pricing import PricingService
from vorpal.modules.ventes.services.quotes import QuoteService
from vorpal.modules.ventes.settings import SalesSettings


class VentesModule(BaseModule):
    """Module Ventes : persistance SQL, publication post-commit et reception des resultats DGI."""

    manifest: ModuleManifest = VENTES_MANIFEST

    def __init__(
        self,
        settings_path: Path | None = None,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._settings_path = settings_path
        self._id_factory = id_factory or (lambda: str(uuid4()))
        self._settings: SalesSettings | None = None
        self._session_factory: sessionmaker[Session] | None = None
        self.uow_factory: Callable[[], SalesUnitOfWork] | None = None
        self.invoice_service: InvoiceService | None = None
        self.customer_service: CustomerService | None = None
        self.pricing_service: PricingService | None = None
        self.quote_service: QuoteService | None = None
        self.order_service: OrderService | None = None
        self.classic_service: ClassicInvoicingService | None = None
        self.query_service: InvoiceQueryService | None = None
        #: D3 : lectures paginees par curseur (clients, paiements, factures).
        self.queries: SalesQueries | None = None
        #: D4 : impayes par curseur (solde net calcule, memes resultats que `query_service`).
        self.unpaid: UnpaidQueries | None = None
        #: D5 : lectures paginees des devis et des commandes (meme contrat que `queries`).
        self.doc_queries: DocumentQueries | None = None
        #: D5 : facade a types simples appelee par la couche HTTP de la Plateforme.
        self.api: SalesApi | None = None
        #: H3 : lecture de l'existant pour l'aperçu d'un import.
        self.import_reader: CustomerImportReader | None = None
        self.import_writer: CustomerImportWriterFactory | None = None  # H4
        self.settings: SalesSettings | None = None
        self.result_handlers: CertificationResultHandlers | None = None

    def install(self, ctx: AppContext) -> None:
        self._settings = SalesSettings.load(self._settings_path)
        SchemaMigrationManager(ctx.db).apply("ventes", MIGRATIONS)
        self._session_factory = sessionmaker(bind=ctx.db)

    def start(self, ctx: AppContext) -> None:
        if self._settings is None or self._session_factory is None:
            self.install(ctx)
        assert self._settings is not None
        assert self._session_factory is not None
        settings = self._settings
        factory = self._session_factory

        def uow_factory() -> SalesUnitOfWork:
            return SqlSalesUnitOfWork(factory, settings)

        deps = ServiceDependencies(
            uow_factory=uow_factory,
            publisher=EventBusSalesPublisher(ctx.event_bus, ctx.clock),
            audit=ctx.audit,
            authz=ctx.authz,
            clock=ctx.clock,
            logger=ctx.logger,
            settings=settings,
            id_factory=self._id_factory,
        )
        handlers = CertificationResultHandlers(deps)
        ctx.event_bus.subscribe(INVOICE_CERTIFIED, handlers.on_certified)
        ctx.event_bus.subscribe(INVOICE_REJECTED, handlers.on_rejected)
        self.uow_factory = uow_factory
        self.invoice_service = InvoiceService(deps)
        pricing = PricingService(deps, ctx.services)
        self.pricing_service = pricing
        self.customer_service = CustomerService(deps)
        self.quote_service = QuoteService(deps, pricing)
        self.order_service = OrderService(deps, pricing)
        self.classic_service = ClassicInvoicingService(deps)
        self.query_service = InvoiceQueryService(deps)
        self.queries = build_sales_queries(factory)
        self.unpaid = build_unpaid_queries(factory, lambda: ctx.clock().date())
        self.doc_queries = build_document_queries(factory)
        self.api = SalesApi(
            settings=settings,
            uow_factory=uow_factory,
            customers=self.customer_service,
            quotes=self.quote_service,
            orders=self.order_service,
            invoices=self.invoice_service,
            classic=self.classic_service,
            invoice_queries=self.query_service,
            queries=self.queries,
            doc_queries=self.doc_queries,
            unpaid=self.unpaid,
        )
        self.settings = settings
        self.result_handlers = handlers
        self.import_reader = CustomerImportReader(factory, settings)
        assert self.customer_service is not None
        self.import_writer = CustomerImportWriterFactory(self.customer_service, self.import_reader)

    def stop(self) -> None:
        self.invoice_service = None
        self.customer_service = None
        self.pricing_service = None
        self.quote_service = None
        self.order_service = None
        self.classic_service = None
        self.query_service = None
        self.queries = None
        self.unpaid = None
        self.doc_queries = None
        self.api = None
        self.import_reader = None
        self.import_writer = None
        self.settings = None
        self.result_handlers = None
        self.uow_factory = None

    def healthcheck(self) -> bool:
        return self.invoice_service is not None and self.result_handlers is not None
