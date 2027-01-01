"""Cycle de vie des factures de vente : brouillon, validation, soumission a la certification."""

from __future__ import annotations

from datetime import date

from vorpal.core import Currency, User
from vorpal.modules.ventes.domain.errors import (
    SalesComplianceError,
    SalesNotFoundError,
    SalesValidationError,
)
from vorpal.modules.ventes.domain.invoices import InvoiceLine, InvoiceStatus, SalesInvoice
from vorpal.modules.ventes.ports.versioning import MetaCapture, insert, persist, store_of
from vorpal.modules.ventes.services.common import (
    ApplicationService,
    PostCommitBatch,
    ensure_active_customer,
)

PERM_INVOICE_CREATE = "ventes.create"
PERM_INVOICE_VALIDATE = "ventes.confirm"


class InvoiceService(ApplicationService):
    """Les avoirs relevent d'un workflow specialise (facture d'origine certifiee) : hors de ce service."""

    def create_draft(
        self,
        actor: User,
        *,
        customer_id: str,
        due_date: date,
        lines: tuple[InvoiceLine, ...],
        currency: Currency | None = None,
        invoice_date: date | None = None,
        order_id: str | None = None,
        invoice_id: str | None = None,
        capture: MetaCapture | None = None,
    ) -> SalesInvoice:
        self._require(actor, PERM_INVOICE_CREATE)
        batch = PostCommitBatch()
        with self._deps.uow_factory() as uow:
            customer = uow.customers.get(customer_id)
            if customer is None:
                raise SalesValidationError(f"Client '{customer_id}' introuvable.")
            ensure_active_customer(customer)
            invoice = SalesInvoice(
                id=invoice_id or self._deps.id_factory(),
                customer_id=customer_id,
                invoice_date=invoice_date or self._today(),
                due_date=due_date,
                currency=currency or self._deps.settings.default_currency,
                lines=lines,
                order_id=order_id,
            )
            insert(store_of(uow, "invoices"), uow.invoices.save, invoice, capture)
            batch.add_audit(
                user=actor.username, action="INVOICE_CREATED", entity="sales_invoice",
                entity_id=invoice.id, after={"status": invoice.status.value},
            )
            uow.commit()
        batch.emit(self._deps)
        return invoice

    def delete_draft(
        self,
        actor: User,
        invoice_id: str,
        *,
        expected_version: int | None = None,
        capture: MetaCapture | None = None,
    ) -> None:
        """Suppression logique d'un brouillon (jamais d'une facture validee, numerotee ou certifiee)."""
        self._require(actor, PERM_INVOICE_CREATE)
        batch = PostCommitBatch()
        with self._deps.uow_factory() as uow:
            invoice = uow.invoices.get(invoice_id)
            if invoice is None:
                raise SalesNotFoundError(f"Facture '{invoice_id}' introuvable.")
            if invoice.status is not InvoiceStatus.DRAFT or invoice.number:
                raise SalesComplianceError("Seul un brouillon sans numero peut etre supprime.")
            store = store_of(uow, "invoices")
            if store is None:
                raise SalesComplianceError("Suppression logique indisponible pour cette unite de travail.")
            meta = store.soft_delete(invoice_id, expected_version)
            if capture is not None:
                capture.meta = meta
            batch.add_audit(
                user=actor.username, action="INVOICE_DRAFT_DELETED", entity="sales_invoice",
                entity_id=invoice_id, before={"status": invoice.status.value},
            )
            uow.commit()
        batch.emit(self._deps)

    def validate_and_submit(
        self,
        actor: User,
        invoice_id: str,
        *,
        expected_version: int | None = None,
        capture: MetaCapture | None = None,
    ) -> SalesInvoice:
        """Valide, numerote, enregistre en SQL puis publie `invoice.ready_for_certification` APRES commit."""
        self._require(actor, PERM_INVOICE_VALIDATE)
        batch = PostCommitBatch()
        with self._deps.uow_factory() as uow:
            invoice = uow.invoices.get(invoice_id)
            if invoice is None:
                raise SalesValidationError(f"Facture '{invoice_id}' introuvable.")
            if invoice.invoice_type != "vente":
                raise SalesComplianceError(
                    "Les avoirs ne passent pas par ce service (facture d'origine certifiee requise)."
                )
            customer = uow.customers.get(invoice.customer_id)
            if customer is None:
                raise SalesValidationError(f"Client '{invoice.customer_id}' introuvable.")
            decimals = self._decimals(invoice.currency)
            # Un numero deja attribue (facture rouverte) est conserve : on ne consomme pas la sequence.
            number = invoice.number or uow.numbers.next_number("invoice", invoice.invoice_date.year)
            validated = invoice.validate(customer=customer, assigned_number=number, decimals=decimals)
            persist(store_of(uow, "invoices"), uow.invoices.save, validated, validated.id, expected_version, capture)
            batch.ready_invoices.append(
                validated.to_invoice_dto(customer, self._deps.settings.seller, decimals=decimals)
            )
            batch.add_audit(
                user=actor.username, action="INVOICE_VALIDATED", entity="sales_invoice",
                entity_id=validated.id,
                before={"status": invoice.status.value},
                after={"status": validated.status.value, "number": validated.number},
            )
            uow.commit()
        batch.emit(self._deps)
        return validated

    def reopen_rejected(
        self,
        actor: User,
        invoice_id: str,
        *,
        new_lines: tuple[InvoiceLine, ...] | None = None,
    ) -> SalesInvoice:
        """Rouvre une facture REJECTED en brouillon (numero conserve selon les reglages), lignes corrigeables."""
        self._require(actor, PERM_INVOICE_VALIDATE)
        batch = PostCommitBatch()
        with self._deps.uow_factory() as uow:
            invoice = uow.invoices.get(invoice_id)
            if invoice is None:
                raise SalesValidationError(f"Facture '{invoice_id}' introuvable.")
            reopened = invoice.reopen_after_rejection(
                preserve_number=self._deps.settings.preserve_number_on_rejected_reopen
            )
            if new_lines is not None:
                reopened = reopened.update_lines(new_lines)
            uow.invoices.save(reopened)
            batch.add_audit(
                user=actor.username, action="INVOICE_REOPENED", entity="sales_invoice",
                entity_id=reopened.id,
                before={"status": invoice.status.value},
                after={"status": reopened.status.value, "number": reopened.number},
            )
            uow.commit()
        batch.emit(self._deps)
        return reopened
