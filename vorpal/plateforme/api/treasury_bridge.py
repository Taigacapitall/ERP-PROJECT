"""Pont entre Ventes et Trésorerie : les modules ne se connaissent pas, la Plateforme les relie.

Le rattrapage est rejouable : un paiement ne crée jamais deux mouvements. Il est appelé après
chaque paiement de Ventes (avec son auteur) et avant chaque lecture de la Trésorerie.
"""

from __future__ import annotations

import logging
from typing import Any

from vorpal.plateforme.api.deps import Access

_log = logging.getLogger("vorpal.plateforme.tresorerie")


def module_api(access: Access, name: str) -> Any | None:
    """Façade d'un module actif pour l'entreprise, sinon ``None``."""
    tenant = access.tenant
    if name not in tenant.modules:
        return None
    return getattr(tenant.module(name), "api", None)


def sales_receipts(access: Access) -> list[dict[str, Any]]:
    sales = module_api(access, "ventes")
    return [] if sales is None else list(sales.cash_receipts())


def mirror_sales_payment(access: Access, payment_id: str) -> None:
    """Après un paiement ou une annulation dans Ventes. Un échec n'annule pas la vente."""
    treasury = module_api(access, "tresorerie")
    if treasury is None:
        return
    try:
        treasury.sync_receipts(sales_receipts(access), actor=access.user, actor_payment_id=payment_id)
    except Exception:  # la prochaine lecture de la Trésorerie rattrapera
        _log.exception("Encaissement %s non reporté en Trésorerie.", payment_id)
