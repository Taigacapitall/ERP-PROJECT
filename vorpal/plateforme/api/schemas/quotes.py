"""Réponses de la famille « devis » (``/quotes``) : décrivent ``jsonable(Quote)``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    IsoDate,
    Page,
    ResponseModel,
    VersionStamp,
)
from vorpal.plateforme.api.schemas.documents import DocumentLineOut

#: Statuts de ``vorpal.modules.ventes.domain.quotes.QuoteStatus`` ; comparés au domaine par un test.
QuoteStatusCode = Literal["DRAFT", "SENT", "ACCEPTED", "REJECTED", "EXPIRED", "CONVERTED"]


class QuoteLineOut(DocumentLineOut):
    pass


class QuoteOut(ResponseModel):
    id: str
    number: str
    customer_id: str
    quote_date: IsoDate
    valid_until: IsoDate
    currency: CurrencyCode
    lines: list[QuoteLineOut]
    status: QuoteStatusCode
    converted_order_id: str | None


class QuoteListItem(QuoteOut, VersionStamp):
    """Élément de ``GET /quotes``."""


class QuotePage(Page[QuoteListItem]):
    pass
