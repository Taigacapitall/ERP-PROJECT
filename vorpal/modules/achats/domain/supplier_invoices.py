"""Facture fournisseur (I1, ADR-054) : saisie d'une facture reçue, rapprochée de la commande et des réceptions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from vorpal.core.money import Currency
from vorpal.modules.achats.domain.errors import PurchaseConflictError, PurchaseValidationError
from vorpal.modules.achats.domain.purchase_orders import PurchaseOrder
from vorpal.modules.achats.domain.totals import compute_line_totals, ensure_decimal


class SupplierInvoiceStatus(str, Enum):
    RECORDED = "RECORDED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class SupplierInvoiceLine:
    order_line_id: str
    quantity: Decimal
    unit_price_ht: Decimal
    vat_rate: Decimal
    discount_rate: Decimal


@dataclass
class SupplierInvoice:
    id: str
    supplier_id: str
    purchase_order_id: str
    reference: str
    invoice_date: date
    due_date: date
    currency: Currency
    lines: tuple[SupplierInvoiceLine, ...]
    total_ht: Decimal
    total_vat: Decimal
    total_ttc: Decimal
    status: SupplierInvoiceStatus = SupplierInvoiceStatus.RECORDED

    def cancel(self) -> None:
        if self.status is not SupplierInvoiceStatus.RECORDED:
            raise PurchaseConflictError("Cette facture fournisseur est deja annulee.")
        self.status = SupplierInvoiceStatus.CANCELLED


def build_lines(
    order: PurchaseOrder,
    already_invoiced: Mapping[str, Decimal],
    requested: list[tuple[str, str, str | None]],
) -> tuple[tuple[SupplierInvoiceLine, ...], Decimal, Decimal, Decimal]:
    """``requested`` : (ligne de commande, quantité, prix HT facturé ou ``None``). Refuse tout excédent."""
    if not requested:
        raise PurchaseValidationError("Une facture fournisseur doit avoir au moins une ligne.")
    by_id = {line.line_id: line for line in order.lines}
    if len({line_id for line_id, _, _ in requested}) != len(requested):
        raise PurchaseValidationError("Une ligne de commande ne peut figurer qu'une fois.")
    lines: list[SupplierInvoiceLine] = []
    ht = vat = ttc = Decimal("0.00")
    for line_id, raw_quantity, raw_price in requested:
        ordered = by_id.get(line_id)
        if ordered is None:
            raise PurchaseValidationError(f"Ligne de commande inconnue : '{line_id}'.")
        quantity = ensure_decimal(raw_quantity, "quantite")
        price = ordered.unit_price_ht.amount if raw_price is None else ensure_decimal(raw_price, "prix")
        remaining = ordered.quantity_received - already_invoiced.get(line_id, Decimal("0"))
        if quantity > remaining:
            raise PurchaseConflictError(
                f"Quantite facturee superieure au recu non facture sur la ligne '{line_id}' ({remaining})."
            )
        if price > ordered.unit_price_ht.amount:
            raise PurchaseConflictError(f"Prix facture superieur au prix commande, ligne '{line_id}'.")
        totals = compute_line_totals(quantity, price, ordered.vat_rate, order.currency, ordered.discount_rate)
        ht += totals.line_ht.amount
        vat += totals.line_vat.amount
        ttc += totals.line_ttc.amount
        lines.append(SupplierInvoiceLine(line_id, quantity, price, ordered.vat_rate, ordered.discount_rate))
    return tuple(lines), ht, vat, ttc
