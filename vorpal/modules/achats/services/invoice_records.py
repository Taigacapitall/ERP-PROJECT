"""Enregistrement des factures fournisseurs (I1). Aucun paiement : hors périmètre."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal

from vorpal.core.audit import AuditLog
from vorpal.core.security import AuthorizationService, User
from vorpal.modules.achats.domain.errors import (
    PurchaseConflictError,
    PurchaseNotFoundError,
    PurchaseValidationError,
)
from vorpal.modules.achats.domain.supplier_invoices import (
    SupplierInvoice,
    SupplierInvoiceStatus,
    build_lines,
)
from vorpal.modules.achats.ports.unit_of_work import PurchaseUnitOfWork
from vorpal.modules.achats.services.common import record_audit, require_permission


class SupplierInvoiceService:
    def __init__(
        self,
        uow_factory: Callable[[], PurchaseUnitOfWork],
        audit: AuditLog,
        authz: AuthorizationService,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._uow_factory, self._audit, self._authz, self._clock = uow_factory, audit, authz, clock

    def record(
        self,
        actor: User,
        *,
        invoice_id: str,
        purchase_order_id: str,
        reference: str,
        invoice_date: date,
        due_date: date | None,
        lines: list[tuple[str, str, str | None]],
    ) -> SupplierInvoice:
        require_permission(self._authz, actor, "achats.create")
        reference = reference.strip()
        if not reference:
            raise PurchaseValidationError("La reference de la facture fournisseur est obligatoire.")
        with self._uow_factory() as uow:
            uow.purchase_orders.lock(purchase_order_id)  # deux saisies concurrentes se suivent
            if uow.supplier_invoices.get(invoice_id) is not None:
                raise PurchaseConflictError(f"La facture '{invoice_id}' existe deja.")
            order = uow.purchase_orders.get(purchase_order_id)
            if order is None:
                raise PurchaseNotFoundError(f"Bon de commande '{purchase_order_id}' introuvable.")
            supplier = uow.suppliers.get(order.supplier_id)
            if supplier is None:
                raise PurchaseNotFoundError(f"Fournisseur '{order.supplier_id}' introuvable.")
            if uow.supplier_invoices.reference_used(order.supplier_id, reference):
                raise PurchaseConflictError(f"Facture '{reference}' deja saisie pour ce fournisseur.")
            invoiced: dict[str, Decimal] = {}
            for other in uow.supplier_invoices.list_by_order(order.id):
                if other.status is SupplierInvoiceStatus.RECORDED:
                    for line in other.lines:
                        invoiced[line.order_line_id] = invoiced.get(line.order_line_id, Decimal("0")) + line.quantity
            built, ht, vat, ttc = build_lines(order, invoiced, lines)
            due = due_date or invoice_date + timedelta(days=supplier.payment_terms_days)
            if due < invoice_date:
                raise PurchaseValidationError("L'echeance precede la date de facture.")
            invoice = SupplierInvoice(
                invoice_id, order.supplier_id, order.id, reference, invoice_date, due, order.currency, built,
                ht, vat, ttc,
            )
            uow.supplier_invoices.add(invoice)
        self._trace(actor, "CREATE", invoice)
        return invoice

    def cancel(self, actor: User, invoice_id: str) -> SupplierInvoice:
        require_permission(self._authz, actor, "achats.approve")
        with self._uow_factory() as uow:
            invoice = uow.supplier_invoices.get(invoice_id)
            if invoice is None:
                raise PurchaseNotFoundError(f"Facture fournisseur '{invoice_id}' introuvable.")
            invoice.cancel()
            uow.supplier_invoices.add(invoice)
        self._trace(actor, "CANCEL", invoice)
        return invoice

    def _trace(self, actor: User, action: str, invoice: SupplierInvoice) -> None:
        record_audit(
            self._audit, actor=actor, action=action, entity="supplier_invoice", entity_id=invoice.id,
            before=None, after={"status": invoice.status.value, "total_ttc": str(invoice.total_ttc)},
            clock=self._clock,
        )
