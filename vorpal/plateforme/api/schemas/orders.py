"""Réponses de la famille « commandes » (``/orders``) : décrivent ``jsonable(SalesOrder)``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    DecimalStr,
    IsoDate,
    MoneyOut,
    Page,
    ResponseModel,
    VersionStamp,
)
from vorpal.plateforme.api.schemas.documents import DocumentLineOut

#: Statuts de ``vorpal.modules.ventes.domain.orders.OrderStatus`` ; comparés au domaine par un test.
OrderStatusCode = Literal["DRAFT", "CONFIRMED", "PARTIALLY_INVOICED", "INVOICED", "CANCELLED"]


class OrderLineOut(DocumentLineOut):
    line_id: str
    invoiced_quantity: DecimalStr


class OrderOut(ResponseModel):
    id: str
    number: str
    customer_id: str
    order_date: IsoDate
    currency: CurrencyCode
    lines: list[OrderLineOut]
    status: OrderStatusCode
    quote_id: str | None
    deposit_required: MoneyOut | None


class OrderListItem(OrderOut, VersionStamp):
    """Élément de ``GET /orders``."""


class OrderPage(Page[OrderListItem]):
    pass
