"""Réponses de la famille « factures » : facture, vue enrichie, impayés, relevé client.

Décrivent ``jsonable(SalesInvoice)`` (création, émission, avoirs, annulation, liste), ``jsonable(InvoiceView)``
(``GET /invoices/{id}``), ``jsonable(UnpaidInvoice)`` plus ``id`` (impayés) et le relevé de
``modules/ventes.py::_statement_json``.
"""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    IsoDate,
    IsoDateTimeUtc,
    MoneyOut,
    Page,
    ResponseModel,
    VersionStamp,
)
from vorpal.plateforme.api.schemas.documents import DocumentLineOut
from vorpal.plateforme.api.schemas.payments import PaymentOut

#: ``vorpal.modules.ventes.domain.invoices.InvoiceStatus`` ; comparé au domaine par un test.
InvoiceStatusCode = Literal["DRAFT", "VALIDATED", "CERTIFIED", "REJECTED"]
#: ``SalesInvoice.invoice_type`` (``Literal["vente", "avoir"]`` du domaine) ; comparé au domaine.
InvoiceTypeCode = Literal["vente", "avoir"]


class InvoiceLineOut(DocumentLineOut):
    order_line_id: str | None


class FiscalStampOut(ResponseModel):
    """Cachet de certification DGI ; ``counters`` : contenu libre (valeurs texte ou entières)."""

    device_id: str
    auth_code: str
    qr_code: str
    certified_at: IsoDateTimeUtc
    counters: dict[str, str | int]


class InvoiceOut(ResponseModel):
    id: str
    customer_id: str
    invoice_date: IsoDate
    due_date: IsoDate
    currency: CurrencyCode
    lines: list[InvoiceLineOut]
    invoice_type: InvoiceTypeCode
    number: str | None
    status: InvoiceStatusCode
    order_id: str | None
    original_invoice_id: str | None
    original_invoice_number: str | None
    total_ht: MoneyOut | None
    total_vat: MoneyOut | None
    total_ttc: MoneyOut | None
    paid_amount: MoneyOut | None
    fiscal_stamp: FiscalStampOut | None
    rejection_reason: str | None


class InvoiceListItem(InvoiceOut, VersionStamp):
    """Élément de ``GET /invoices``."""


class InvoicePage(Page[InvoiceListItem]):
    pass


class InvoiceViewOut(ResponseModel):
    """``GET /invoices/{id}`` : la facture et ses montants calculés (avoirs, encaissements, solde net)."""

    invoice: InvoiceOut
    customer_name: str
    credited: MoneyOut
    paid: MoneyOut
    net_due: MoneyOut
    days_overdue: int
    label: str
    cancelled: bool


class UnpaidInvoiceOut(ResponseModel):
    """Élément de ``GET /unpaid-invoices`` (sans l'estampille de version)."""

    id: str
    invoice: InvoiceOut
    customer_name: str
    credited: MoneyOut
    paid: MoneyOut
    net_due: MoneyOut
    days_overdue: int


class UnpaidInvoiceListItem(UnpaidInvoiceOut, VersionStamp):
    pass


class UnpaidInvoicePage(Page[UnpaidInvoiceListItem]):
    pass


class CurrencyTotalsOut(ResponseModel):
    invoiced: MoneyOut
    credited: MoneyOut
    paid: MoneyOut
    balance: MoneyOut


class CustomerStatementOut(ResponseModel):
    """``GET /customers/{id}/statement`` ; ``totals`` est indexé par code de devise (``USD``, ``CDF``)."""

    customer_id: str
    customer_name: str
    invoices: list[InvoiceViewOut]
    payments: list[PaymentOut]
    totals: dict[CurrencyCode, CurrencyTotalsOut]


__all__ = [
    "CurrencyTotalsOut",
    "CustomerStatementOut",
    "FiscalStampOut",
    "InvoiceLineOut",
    "InvoiceListItem",
    "InvoiceOut",
    "InvoicePage",
    "InvoiceStatusCode",
    "InvoiceTypeCode",
    "InvoiceViewOut",
    "UnpaidInvoiceListItem",
    "UnpaidInvoiceOut",
    "UnpaidInvoicePage",
]
