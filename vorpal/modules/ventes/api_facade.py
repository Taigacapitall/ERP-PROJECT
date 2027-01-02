"""Facade d'API du module Ventes (brique D5).

La Plateforme n'a pas le droit d'importer `vorpal.modules.*` (regle R1/R2, test d'architecture). Or les
services Ventes attendent des objets du domaine (`LineInput`, `InvoiceLine`, `ContactPerson`,
`PaymentMethod`, `Money`...). Cette facade, ajoutee au module (jamais l'inverse), traduit des types simples
(chaines, dates, dictionnaires) vers ces objets, appelle les services EXISTANTS et rend les entites du
domaine. Elle ne contient aucune regle metier : validations de FORME seulement (montants en chaines
decimales strictes, devises et modes de paiement connus, bornes de longueur) ; toute regle metier reste
dans les services et le domaine.

Contrats :
- les montants et quantites arrivent en chaines decimales (`"12.50"`), jamais en nombres flottants ;
- une erreur de forme leve `SalesValidationError` (422), une ressource absente `SalesNotFoundError` (404) ;
- les identifiants fournis par le client sont valides par la Plateforme (UUID canoniques) ;
- le versionnement (`expected_version`, `MetaCapture`) n'est transmis que la ou le service le porte :
  clients, paiements et brouillons de facture. Devis, commandes et les operations d'emission, d'avoir et
  d'annulation de facture n'ont PAS de garde de version dans leurs services : la facade ne la simule pas.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from importlib.util import find_spec
from typing import Any

from vorpal.core import Currency, Money, User
from vorpal.core.errors import ComplianceError, ExternalServiceError
from vorpal.modules.ventes.api_summaries import InvoiceSummary, TaxGroupInfo, summarize
from vorpal.modules.ventes.domain.customers import ContactPerson, Customer
from vorpal.modules.ventes.domain.errors import (
    SalesConflictError,
    SalesNotFoundError,
    SalesValidationError,
)
from vorpal.modules.ventes.domain.invoices import InvoiceLine, InvoiceStatus, SalesInvoice
from vorpal.modules.ventes.domain.orders import SalesOrder
from vorpal.modules.ventes.domain.payments import Payment, PaymentMethod
from vorpal.modules.ventes.domain.quotes import Quote
from vorpal.modules.ventes.ports.queries import (
    DocumentQueries,
    ListQueries,
    SalesQueries,
    UnpaidQueries,
)
from vorpal.modules.ventes.ports.unit_of_work import SalesUnitOfWork
from vorpal.modules.ventes.ports.versioning import EntityMeta, MetaCapture
from vorpal.modules.ventes.services.classic_invoicing import ClassicInvoicingService
from vorpal.modules.ventes.services.common import LineInput
from vorpal.modules.ventes.services.customers import CustomerService
from vorpal.modules.ventes.services.documents import (
    export_invoices_csv,
    invoice_model,
    quote_model,
    render_pdf,
)
from vorpal.modules.ventes.services.invoice_queries import (
    CustomerStatement,
    InvoiceQueryService,
    InvoiceView,
)
from vorpal.modules.ventes.services.invoices import InvoiceService
from vorpal.modules.ventes.services.orders import OrderService
from vorpal.modules.ventes.services.quotes import QuoteService
from vorpal.modules.ventes.settings import SalesSettings

#: Montant ou quantite : decimal positif ou nul, sans signe, sans exposant, au plus 6 decimales.
_DECIMAL = re.compile(r"^[0-9]{1,18}(\.[0-9]{1,6})?$")
#: Nombre maximal de lignes d'un document et de lettrages d'un paiement (borne de forme).
MAX_LINES = 200
MAX_ALLOCATIONS = 50
#: Nombre maximal de lignes d'un export CSV (l'export charge les vues en memoire : voir les limites D5).
EXPORT_MAX_ROWS = 5000

#: Ressources de lecture paginee exposees par `list_port`.
RESOURCES: tuple[str, ...] = ("customers", "payments", "invoices", "quotes", "orders", "unpaid")


# ------------------------------------------------------------------ analyse de forme (fonctions pures)
def parse_decimal(raw: object, field: str) -> Decimal:
    """Chaine decimale stricte -> `Decimal` (jamais de flottant, d'exposant, de NaN ni de signe)."""
    if not isinstance(raw, str) or _DECIMAL.fullmatch(raw) is None:
        raise SalesValidationError(f"Le champ '{field}' doit etre un nombre decimal positif en chaine.")
    return Decimal(raw)


def parse_percent(raw: object, field: str) -> Decimal:
    value = parse_decimal(raw, field)
    if value > Decimal("100"):
        raise SalesValidationError(f"Le champ '{field}' doit etre compris entre 0 et 100.")
    return value


def parse_currency(raw: str, field: str = "currency") -> Currency:
    try:
        return Currency(raw)
    except ValueError as exc:
        raise SalesValidationError(f"Devise inconnue pour le champ '{field}'.") from exc


def parse_method(raw: str) -> PaymentMethod:
    try:
        return PaymentMethod(raw)
    except ValueError as exc:
        raise SalesValidationError("Mode de paiement inconnu.") from exc


def parse_status(raw: str | None) -> InvoiceStatus | None:
    if raw is None:
        return None
    try:
        return InvoiceStatus(raw)
    except ValueError as exc:
        raise SalesValidationError("Statut de facture inconnu.") from exc


def _check_count(items: Sequence[object], maximum: int, field: str) -> None:
    if len(items) > maximum:
        raise SalesValidationError(f"Le champ '{field}' ne peut pas depasser {maximum} elements.")


def _meta(capture: MetaCapture) -> EntityMeta:
    meta = capture.meta
    if meta is None:  # le service doit toujours renseigner la capture : sinon l'ETag serait faux
        raise SalesConflictError("Metadonnees de version indisponibles apres l'ecriture.")
    return meta


@dataclass(frozen=True)
class PdfDocument:
    """PDF genere : octets, numero du document et type (`facture`, `avoir`, `devis`)."""

    content: bytes
    number: str
    kind: str


class SalesApi:
    """Operations Ventes a types simples, appelees par la couche HTTP (Plateforme, brique D5)."""

    def __init__(
        self,
        *,
        settings: SalesSettings,
        uow_factory: Callable[[], SalesUnitOfWork],
        customers: CustomerService,
        quotes: QuoteService,
        orders: OrderService,
        invoices: InvoiceService,
        classic: ClassicInvoicingService,
        invoice_queries: InvoiceQueryService,
        queries: SalesQueries,
        doc_queries: DocumentQueries,
        unpaid: UnpaidQueries,
    ) -> None:
        self._settings = settings
        self._uow_factory = uow_factory
        self._customers = customers
        self._quotes = quotes
        self._orders = orders
        self._invoices = invoices
        self._classic = classic
        self._invoice_queries = invoice_queries
        self._ports: dict[str, ListQueries[Any]] = {
            "customers": queries.customers,
            "payments": queries.payments,
            "invoices": queries.invoices,
            "quotes": doc_queries.quotes,
            "orders": doc_queries.orders,
            "unpaid": unpaid,
        }

    # ------------------------------------------------------------------ lecture (ports D3 / D4)
    def list_port(self, resource: str) -> ListQueries[Any]:
        """Port de lecture pagine d'une ressource (curseur, filtres et tri deja definis par D3/D4)."""
        port = self._ports.get(resource)
        if port is None:
            raise SalesNotFoundError(f"Ressource inconnue : '{resource}'.")
        return port

    def get_versioned(self, resource: str, entity_id: str) -> tuple[Any, EntityMeta]:
        """Une entite vivante et ses metadonnees ; `SalesNotFoundError` si absente."""
        found = self.list_port(resource).get_versioned(entity_id)
        if found is None:
            raise SalesNotFoundError(f"Ressource introuvable : '{entity_id}'.")
        return found.entity, found.meta

    # ------------------------------------------------------------------ clients
    def create_customer(
        self,
        actor: User,
        *,
        customer_id: str | None,
        name: str,
        nif: str | None,
        rccm: str | None,
        address: str | None,
        contacts: Sequence[Mapping[str, str | None]],
        payment_terms_days: int | None,
        payment_terms_label: str | None,
        preferred_currency: str | None,
    ) -> tuple[Customer, EntityMeta]:
        _check_count(contacts, MAX_LINES, "contacts")
        capture = MetaCapture()
        customer = self._customers.create_customer(
            actor,
            name=name,
            nif=nif,
            rccm=rccm,
            address=address,
            contacts=[self._contact(c) for c in contacts],
            payment_terms_days=payment_terms_days,
            payment_terms_label=payment_terms_label,
            preferred_currency=parse_currency(preferred_currency, "preferred_currency")
            if preferred_currency
            else None,
            customer_id=customer_id,
            capture=capture,
        )
        return customer, _meta(capture)

    def update_customer(
        self,
        actor: User,
        customer_id: str,
        *,
        expected_version: int | None,
        name: str | None,
        nif: str | None,
        rccm: str | None,
        address: str | None,
        contacts: Sequence[Mapping[str, str | None]] | None,
        payment_terms_days: int | None,
        payment_terms_label: str | None,
        preferred_currency: str | None,
    ) -> tuple[Customer, EntityMeta]:
        if contacts is not None:
            _check_count(contacts, MAX_LINES, "contacts")
        capture = MetaCapture()
        customer = self._customers.update_customer(
            actor,
            customer_id,
            name=name,
            nif=nif,
            rccm=rccm,
            address=address,
            contacts=[self._contact(c) for c in contacts] if contacts is not None else None,
            payment_terms_days=payment_terms_days,
            payment_terms_label=payment_terms_label,
            preferred_currency=parse_currency(preferred_currency, "preferred_currency")
            if preferred_currency
            else None,
            expected_version=expected_version,
            capture=capture,
        )
        return customer, _meta(capture)

    def set_customer_active(
        self, actor: User, customer_id: str, *, active: bool, expected_version: int | None
    ) -> tuple[Customer, EntityMeta]:
        capture = MetaCapture()
        if active:
            customer = self._customers.reactivate_customer(
                actor, customer_id, expected_version=expected_version, capture=capture
            )
        else:
            customer = self._customers.deactivate_customer(
                actor, customer_id, expected_version=expected_version, capture=capture
            )
        return customer, _meta(capture)

    def customer_statement(
        self, actor: User, customer_id: str, *, as_of: date | None
    ) -> CustomerStatement:
        return self._invoice_queries.customer_statement(actor, customer_id, as_of=as_of)

    @staticmethod
    def _contact(raw: Mapping[str, str | None]) -> ContactPerson:
        name = raw.get("name")
        if not isinstance(name, str):
            raise SalesValidationError("Le nom du contact est obligatoire.")
        return ContactPerson(
            name=name, email=raw.get("email"), phone=raw.get("phone"), role=raw.get("role")
        )

    # ------------------------------------------------------------------ devis
    def create_quote(
        self,
        actor: User,
        *,
        quote_id: str | None,
        customer_id: str,
        valid_until: date,
        lines: Sequence[Mapping[str, str | None]],
        currency: str | None,
        quote_date: date | None,
    ) -> Quote:
        chosen = self._document_currency(customer_id, currency)
        return self._quotes.create_quote(
            actor,
            customer_id=customer_id,
            valid_until=valid_until,
            lines=self._line_inputs(lines, chosen),
            currency=chosen,
            quote_date=quote_date,
            quote_id=quote_id,
        )

    def get_quote(self, actor: User, quote_id: str) -> Quote:
        return self._quotes.get_quote(actor, quote_id)

    def quote_action(self, actor: User, quote_id: str, action: str) -> Quote:
        """`send`, `accept` ou `reject` : transitions du devis, regles dans `QuoteService`."""
        if action == "send":
            return self._quotes.send_quote(actor, quote_id)
        if action == "accept":
            return self._quotes.accept_quote(actor, quote_id)
        if action == "reject":
            return self._quotes.reject_quote(actor, quote_id)
        raise SalesValidationError("Action de devis inconnue.")

    # ------------------------------------------------------------------ commandes
    def create_order(
        self,
        actor: User,
        *,
        order_id: str | None,
        customer_id: str,
        lines: Sequence[Mapping[str, str | None]],
        currency: str | None,
        order_date: date | None,
    ) -> SalesOrder:
        chosen = self._document_currency(customer_id, currency)
        return self._orders.create_order(
            actor,
            customer_id=customer_id,
            lines=self._line_inputs(lines, chosen),
            currency=chosen,
            order_date=order_date,
            order_id=order_id,
        )

    def create_order_from_quote(
        self, actor: User, quote_id: str, *, order_id: str | None, order_date: date | None
    ) -> SalesOrder:
        return self._orders.create_from_quote(
            actor, quote_id, order_date=order_date, order_id=order_id
        )

    def get_order(self, actor: User, order_id: str) -> SalesOrder:
        return self._orders.get_order(actor, order_id)

    def update_order_lines(
        self, actor: User, order_id: str, lines: Sequence[Mapping[str, str | None]]
    ) -> SalesOrder:
        order = self._orders.get_order(actor, order_id)
        return self._orders.update_order_lines(
            actor, order_id, self._line_inputs(lines, order.currency)
        )

    def set_order_deposit(
        self,
        actor: User,
        order_id: str,
        *,
        percent: str | None,
        amount: str | None,
    ) -> SalesOrder:
        if (percent is None) == (amount is None):
            raise SalesValidationError("Indiquez soit 'percent', soit 'amount' (un seul des deux).")
        if percent is not None:
            return self._orders.set_deposit(
                actor, order_id, percent=parse_percent(percent, "percent")
            )
        order = self._orders.get_order(actor, order_id)
        return self._orders.set_deposit(
            actor, order_id, amount=Money(parse_decimal(amount, "amount"), order.currency)
        )

    def order_action(self, actor: User, order_id: str, action: str) -> SalesOrder:
        """`confirm` ou `cancel` : transitions de la commande, regles dans `OrderService`."""
        if action == "confirm":
            return self._orders.confirm_order(actor, order_id)
        if action == "cancel":
            return self._orders.cancel_order(actor, order_id)
        raise SalesValidationError("Action de commande inconnue.")

    # ------------------------------------------------------------------ factures
    def create_draft_invoice(
        self,
        actor: User,
        *,
        invoice_id: str | None,
        customer_id: str,
        due_date: date,
        lines: Sequence[Mapping[str, str | None]],
        currency: str | None,
        invoice_date: date | None,
    ) -> tuple[SalesInvoice, EntityMeta]:
        _check_count(lines, MAX_LINES, "lines")
        chosen = self._document_currency(customer_id, currency)
        capture = MetaCapture()
        invoice = self._invoices.create_draft(
            actor,
            customer_id=customer_id,
            due_date=due_date,
            lines=tuple(self._invoice_line(raw, chosen) for raw in lines),
            currency=chosen,
            invoice_date=invoice_date,
            invoice_id=invoice_id,
            capture=capture,
        )
        return invoice, _meta(capture)

    def invoice_from_order(
        self,
        actor: User,
        order_id: str,
        *,
        quantities: Mapping[str, str] | None,
        invoice_date: date | None,
        due_date: date | None,
    ) -> tuple[SalesInvoice, EntityMeta]:
        """Brouillon depuis une commande. Le service n'accepte ni identifiant client ni capture :
        la version est relue juste apres l'ecriture (limite documentee)."""
        parsed = (
            {k: parse_decimal(v, f"quantities.{k}") for k, v in quantities.items()}
            if quantities is not None
            else None
        )
        invoice = self._classic.invoice_from_order(
            actor, order_id, quantities=parsed, invoice_date=invoice_date, due_date=due_date
        )
        _, meta = self.get_versioned("invoices", invoice.id)
        return invoice, meta

    def delete_draft_invoice(
        self, actor: User, invoice_id: str, *, expected_version: int | None
    ) -> None:
        self._invoices.delete_draft(actor, invoice_id, expected_version=expected_version)

    def issue_invoice(self, actor: User, invoice_id: str) -> tuple[SalesInvoice, EntityMeta]:
        """Emission classique (sans DGI). `issue_invoice` n'a pas de garde de version."""
        self.get_versioned("invoices", invoice_id)  # 404 coherent (le service leve une erreur 422)
        invoice = self._classic.issue_invoice(actor, invoice_id)
        _, meta = self.get_versioned("invoices", invoice_id)
        return invoice, meta

    def credit_invoice(
        self,
        actor: User,
        invoice_id: str,
        *,
        reason: str,
        lines: Sequence[Mapping[str, str | None]] | None,
        credit_date: date | None,
    ) -> SalesInvoice:
        existing, _ = self.get_versioned("invoices", invoice_id)
        parsed: tuple[InvoiceLine, ...] | None = None
        if lines is not None:
            _check_count(lines, MAX_LINES, "lines")
            parsed = tuple(self._invoice_line(raw, existing.currency) for raw in lines)
        return self._classic.credit_invoice(
            actor, invoice_id, reason=reason, lines=parsed, credit_date=credit_date
        )

    def cancel_invoice(self, actor: User, invoice_id: str, *, reason: str) -> SalesInvoice:
        self.get_versioned("invoices", invoice_id)
        return self._classic.cancel_invoice(actor, invoice_id, reason=reason)

    def invoice_view(self, actor: User, invoice_id: str, *, as_of: date | None) -> InvoiceView:
        self.get_versioned("invoices", invoice_id)
        return self._invoice_queries.get_invoice(actor, invoice_id, as_of=as_of)

    # ------------------------------------------------------------------ port de lecture fiscale (I4)
    def fiscal_source(self, actor: User, invoice_id: str) -> tuple[Any, bool]:
        """Facture émise au format du noyau, et « annulée » (avoirs couvrant le total)."""
        self._invoice_queries.ensure_can_view(actor)
        self.get_versioned("invoices", invoice_id)  # 404 cohérent
        with self._uow_factory() as uow:
            return self._fiscal_view(uow, uow.invoices.get(invoice_id))

    def fiscal_source_by_number(self, actor: User, number: str) -> tuple[Any, bool]:
        self._invoice_queries.ensure_can_view(actor)
        with self._uow_factory() as uow:
            return self._fiscal_view(uow, uow.invoices.get_by_number(number))

    def _fiscal_view(self, uow: Any, invoice: SalesInvoice | None) -> tuple[Any, bool]:
        if invoice is None:
            raise SalesNotFoundError("Facture introuvable.")
        issued = invoice.status.value in ("VALIDATED", "CERTIFIED")
        if not issued or invoice.invoice_type != "vente" or invoice.number is None:
            raise ComplianceError("Seule une facture de vente émise peut être soumise.", code="dgi_invoice_not_issued")
        customer = uow.customers.get(invoice.customer_id)
        if customer is None:
            raise SalesNotFoundError("Client introuvable.")
        credited = sum(
            (note.total_ttc.amount for note in uow.invoices.list_credit_notes_for_invoice(invoice.id)
             if note.total_ttc is not None),
            Decimal("0"),
        )
        dto = invoice.to_invoice_dto(
            customer, self._settings.seller, decimals=self._settings.rounding.decimals_for(invoice.currency)
        )
        return dto, invoice.total_ttc is not None and abs(credited) >= invoice.total_ttc.amount

    # ------------------------------------------------------------------ résumés et taxes (E4a)
    def invoice_summaries(
        self, actor: User, ids: Sequence[str], *, as_of: date | None
    ) -> list[InvoiceSummary]:
        """Résumés des factures vivantes du lot ; les identifiants inconnus sont absents."""
        self._invoice_queries.ensure_can_view(actor)
        port = self._ports["invoices"]
        alive = [invoice_id for invoice_id in ids if port.get_versioned(invoice_id) is not None]
        views = self._invoice_queries.get_invoices(actor, alive, as_of=as_of)
        return [summarize(view) for view in views]

    def tax_groups(self, actor: User) -> list[TaxGroupInfo]:
        self._invoice_queries.ensure_can_view(actor)
        return [
            TaxGroupInfo(g.code, g.label, g.vat_rate, g.is_out_of_scope) for g in self._settings.tax_groups
        ]

    # ------------------------------------------------------------------ paiements
    def record_payment(
        self,
        actor: User,
        *,
        payment_id: str | None,
        customer_id: str,
        amount: str,
        currency: str,
        method: str,
        payment_date: date | None,
        reference: str | None,
        allocations: Sequence[tuple[str, str]],
    ) -> tuple[Payment, EntityMeta]:
        _check_count(allocations, MAX_ALLOCATIONS, "allocations")
        cur = parse_currency(currency)
        self._require_customer(customer_id)  # 404 (comme devis/commandes/factures), pas 422
        capture = MetaCapture()
        payment = self._classic.record_payment(
            actor,
            customer_id=customer_id,
            amount=Money(parse_decimal(amount, "amount"), cur),
            method=parse_method(method),
            payment_date=payment_date,
            reference=reference,
            allocations=[
                (invoice_id, Money(parse_decimal(part, "allocations.amount"), cur))
                for invoice_id, part in allocations
            ],
            payment_id=payment_id,
            capture=capture,
        )
        return payment, _meta(capture)

    def allocate_payment(
        self,
        actor: User,
        payment_id: str,
        *,
        invoice_id: str,
        amount: str,
        allocated_at: date | None,
        expected_version: int | None,
    ) -> tuple[Payment, EntityMeta]:
        payment, _ = self.get_versioned("payments", payment_id)
        capture = MetaCapture()
        updated = self._classic.allocate_payment(
            actor,
            payment_id,
            invoice_id,
            Money(parse_decimal(amount, "amount"), payment.amount.currency),
            allocated_at=allocated_at,
            expected_version=expected_version,
            capture=capture,
        )
        return updated, _meta(capture)

    def cancel_payment(
        self, actor: User, payment_id: str, *, expected_version: int | None
    ) -> tuple[Payment, EntityMeta]:
        self.get_versioned("payments", payment_id)
        capture = MetaCapture()
        cancelled = self._classic.cancel_payment(
            actor, payment_id, expected_version=expected_version, capture=capture
        )
        return cancelled, _meta(capture)

    def cash_receipts(self) -> list[dict[str, Any]]:
        """Tous les encaissements, pour que la Plateforme les reporte en Trésorerie."""
        with self._uow_factory() as uow:
            names = {c.id: c.name for c in uow.customers.list_all()}
            return [
                {
                    "payment_id": p.id, "customer_id": p.customer_id,
                    "customer_name": names.get(p.customer_id, p.customer_id), "amount": p.amount.amount,
                    "currency": p.currency.value, "method": p.method.value, "payment_date": p.payment_date,
                    "reference": p.reference, "cancelled": p.status.value == "CANCELLED",
                }
                for p in uow.payments.list_all()
            ]

    # ------------------------------------------------------------------ exports
    def invoice_pdf(self, actor: User, invoice_id: str, *, as_of: date | None) -> PdfDocument:
        """PDF d'une facture ou d'un avoir EMIS (numerote) ; un brouillon est refuse (409)."""
        view = self.invoice_view(actor, invoice_id, as_of=as_of)
        invoice = view.invoice
        if invoice.number is None:
            raise SalesConflictError("Seule une facture emise (numerotee) peut etre imprimee.")
        customer = self._customers.get_customer(actor, invoice.customer_id)
        with self._uow_factory() as uow:
            payments = uow.payments.list_by_customer(invoice.customer_id)
        decimals = self._settings.rounding.decimals_for(invoice.currency)
        model = invoice_model(view, customer, self._settings.seller, payments, decimals=decimals)
        content = self._render(model)
        kind = "avoir" if invoice.invoice_type == "avoir" else "facture"
        return PdfDocument(content=content, number=invoice.number, kind=kind)

    def quote_pdf(self, actor: User, quote_id: str) -> PdfDocument:
        quote = self._quotes.get_quote(actor, quote_id)
        customer = self._customers.get_customer(actor, quote.customer_id)
        decimals = self._settings.rounding.decimals_for(quote.currency)
        model = quote_model(quote, customer, self._settings.seller, decimals=decimals)
        return PdfDocument(content=self._render(model), number=quote.number, kind="devis")

    def invoices_csv(
        self,
        actor: User,
        *,
        customer_id: str | None,
        status: str | None,
        invoice_type: str | None,
        unpaid_only: bool,
        date_from: date | None,
        date_to: date | None,
        as_of: date | None,
    ) -> str:
        """CSV des factures filtrees ; cellules texte protegees contre l'injection de formule."""
        if invoice_type is not None and invoice_type not in ("vente", "avoir"):
            raise SalesValidationError("Type de facture inconnu.")
        views = self._invoice_queries.list_invoices(
            actor,
            customer_id=customer_id,
            status=parse_status(status),
            invoice_type=invoice_type,
            unpaid_only=unpaid_only,
            date_from=date_from,
            date_to=date_to,
            as_of=as_of,
        )
        if len(views) > EXPORT_MAX_ROWS:
            raise SalesValidationError(
                f"Export trop volumineux (plus de {EXPORT_MAX_ROWS} lignes) : affinez les filtres."
            )
        return export_invoices_csv(views)

    @staticmethod
    def _render(model: Any) -> bytes:
        if find_spec("reportlab") is None:
            raise ExternalServiceError(
                "Le rendu PDF n'est pas disponible sur ce serveur.", code="pdf_unavailable"
            )
        return render_pdf(model)

    # ------------------------------------------------------------------ interne
    def _require_customer(self, customer_id: str) -> None:
        with self._uow_factory() as uow:
            if uow.customers.get(customer_id) is None:
                raise SalesNotFoundError(f"Client introuvable : '{customer_id}'.")

    def _document_currency(self, customer_id: str, currency: str | None) -> Currency:
        if currency:
            return parse_currency(currency)
        with self._uow_factory() as uow:
            customer = uow.customers.get(customer_id)
        if customer is None:
            raise SalesNotFoundError(f"Client introuvable : '{customer_id}'.")
        preferred: Currency = customer.preferred_currency
        return preferred

    @staticmethod
    def _line_inputs(
        lines: Sequence[Mapping[str, str | None]], currency: Currency
    ) -> list[LineInput]:
        if not lines:
            raise SalesValidationError("Au moins une ligne est obligatoire.")
        _check_count(lines, MAX_LINES, "lines")
        result: list[LineInput] = []
        for raw in lines:
            price = raw.get("unit_price_ht")
            result.append(
                LineInput(
                    item_code=raw.get("item_code"),
                    designation=raw.get("designation"),
                    quantity=parse_decimal(raw.get("quantity") or "1", "quantity"),
                    unit_price_ht=(
                        Money(parse_decimal(price, "unit_price_ht"), currency)
                        if price is not None
                        else None
                    ),
                    discount_percent=parse_percent(raw.get("discount_percent") or "0", "discount_percent"),
                    tax_group=raw.get("tax_group"),
                )
            )
        return result

    def _invoice_line(self, raw: Mapping[str, str | None], currency: Currency) -> InvoiceLine:
        """Ligne de facture : le taux de TVA et le hors-champ viennent du groupe de taxe configure."""
        group_code = raw.get("tax_group") or "A"
        group = self._settings.get_tax_group(group_code)
        if group is None:
            raise SalesValidationError(f"Groupe de taxe inconnu : '{group_code}'.")
        price = raw.get("unit_price_ht")
        if price is None:
            raise SalesValidationError("Le prix unitaire HT est obligatoire sur une ligne de facture.")
        return InvoiceLine(
            item_code=raw.get("item_code"),
            designation=raw.get("designation") or "",
            quantity=parse_decimal(raw.get("quantity") or "1", "quantity"),
            unit_price_ht=Money(parse_decimal(price, "unit_price_ht"), currency),
            discount_percent=parse_percent(raw.get("discount_percent") or "0", "discount_percent"),
            tax_group=group.code,
            vat_rate=group.vat_rate,
            is_out_of_scope=group.is_out_of_scope,
        )


__all__ = [
    "EXPORT_MAX_ROWS",
    "MAX_ALLOCATIONS",
    "MAX_LINES",
    "RESOURCES",
    "PdfDocument",
    "SalesApi",
    "parse_currency",
    "parse_decimal",
    "parse_method",
    "parse_percent",
    "parse_status",
]
