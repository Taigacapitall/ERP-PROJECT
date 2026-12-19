"""Lignes et statuts partagés par devis, commandes et factures (même ``jsonable`` de lignes du domaine)."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import DecimalStr, MoneyOut, ResponseModel


class DocumentLineOut(ResponseModel):
    """Ligne commune ; commandes et factures ajoutent un champ chacune (voir leurs modules)."""

    item_code: str | None
    designation: str
    quantity: DecimalStr
    unit_price_ht: MoneyOut
    discount_percent: DecimalStr
    tax_group: str
    vat_rate: DecimalStr
    is_out_of_scope: bool
