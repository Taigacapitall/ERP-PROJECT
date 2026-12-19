"""Réponses de la famille « paiements » (``/payments``) : décrivent ``jsonable(Payment)``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDate, MoneyOut, Page, ResponseModel, VersionStamp

#: ``vorpal.modules.ventes.domain.payments.PaymentMethod`` et ``PaymentStatus`` ; comparés au domaine.
PaymentMethodCode = Literal["CASH", "BANK_TRANSFER", "MOBILE_MONEY"]
PaymentStatusCode = Literal["RECORDED", "CANCELLED"]


class AllocationOut(ResponseModel):
    id: str
    payment_id: str
    invoice_id: str
    amount: MoneyOut
    allocated_at: IsoDate


class PaymentOut(ResponseModel):
    id: str
    customer_id: str
    amount: MoneyOut
    payment_date: IsoDate
    method: PaymentMethodCode
    reference: str | None
    order_id: str | None
    status: PaymentStatusCode
    allocations: list[AllocationOut]


class PaymentListItem(PaymentOut, VersionStamp):
    """Élément de ``GET /payments``."""


class PaymentPage(Page[PaymentListItem]):
    pass
