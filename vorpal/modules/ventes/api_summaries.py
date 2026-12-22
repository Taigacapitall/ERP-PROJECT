"""Types simples des résumés de factures et des groupes de taxe (façade D5, ajout E4a).

Règle `display_state`, première condition vraie :
1. `draft` : brouillon ;
2. `rejected` : rejetée ;
3. `credit_note` : avoir ;
4. `cancelled` : facture annulée par avoir ;
5. `paid` : émise ou certifiée, solde net <= 0 ;
6. `overdue` : émise ou certifiée, solde net > 0, jours de retard > 0 ;
7. `issued` : sinon.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from vorpal.core import Money
from vorpal.modules.ventes.domain.invoices import InvoiceStatus
from vorpal.modules.ventes.services.invoice_queries import InvoiceView


@dataclass(frozen=True)
class InvoiceSummary:
    id: str
    customer_id: str
    customer_name: str
    display_state: str
    label: str
    credited: Money
    paid: Money
    net_due: Money
    days_overdue: int


@dataclass(frozen=True)
class TaxGroupInfo:
    code: str
    label: str
    vat_rate: Decimal
    is_out_of_scope: bool


def display_state(view: InvoiceView) -> str:
    status = view.invoice.status
    if status == InvoiceStatus.DRAFT:
        return "draft"
    if status == InvoiceStatus.REJECTED:
        return "rejected"
    if view.invoice.invoice_type == "avoir":
        return "credit_note"
    if view.cancelled:
        return "cancelled"
    if view.net_due.amount <= 0:
        return "paid"
    return "overdue" if view.days_overdue > 0 else "issued"


def summarize(view: InvoiceView) -> InvoiceSummary:
    return InvoiceSummary(
        id=view.invoice.id,
        customer_id=view.invoice.customer_id,
        customer_name=view.customer_name,
        display_state=display_state(view),
        label=view.label,
        credited=view.credited,
        paid=view.paid,
        net_due=view.net_due,
        days_overdue=view.days_overdue,
    )


__all__ = ["InvoiceSummary", "TaxGroupInfo", "display_state", "summarize"]
