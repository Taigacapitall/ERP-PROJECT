"""Réponses de la famille « clients » (``/customers``) : décrivent ``jsonable(Customer)``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import CurrencyCode, Page, ResponseModel, VersionStamp

#: Types de partenaire du Core (``vorpal.core.partners.PartnerType``) ; comparés au Core par un test.
PartnerKind = Literal["client", "fournisseur", "employe"]


class PartnerOut(ResponseModel):
    id: str
    name: str
    partner_type: PartnerKind
    nif: str | None
    rccm: str | None
    address: str | None


class ContactOut(ResponseModel):
    name: str
    email: str | None
    phone: str | None
    role: str | None


class PaymentTermsOut(ResponseModel):
    days: int
    label: str


class CustomerOut(ResponseModel):
    """Un client (détail, création, modification, activation) ; la version est dans l'en-tête ETag."""

    partner: PartnerOut
    contacts: list[ContactOut]
    payment_terms: PaymentTermsOut
    preferred_currency: CurrencyCode
    is_active: bool


class CustomerListItem(CustomerOut, VersionStamp):
    """Élément de ``GET /customers`` : le client et son estampille de version."""


class CustomerPage(Page[CustomerListItem]):
    pass
