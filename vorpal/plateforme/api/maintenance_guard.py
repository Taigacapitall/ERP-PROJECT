"""Contrôle serveur du mode maintenance à chaque requête d'entreprise (brique C4).

Placé à côté de ``SubscriptionGate`` dans la garde que toute route d'entreprise traverse
(``deps._company_access``) : les routes futures sont couvertes d'office. La session n'est pas révoquée.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.tenancy.maintenance import in_maintenance
from vorpal.plateforme.tenancy.runtime import TenantRuntime

RETRY_AFTER_SECONDS = 60


def enforce_maintenance(db: Session, entreprise_id: str, runtime: TenantRuntime) -> None:
    """503 ``maintenance`` si l'entreprise est en cours de mise à jour.

    Le contexte ouvert est aussi retiré du cache : ses connexions sont rendues à la migration (le rôle de
    l'entreprise est limité) et la requête suivante le reconstruit sur le schéma à jour.
    """
    if not in_maintenance(db, entreprise_id):
        return
    runtime.invalidate(entreprise_id)
    raise ApiError(
        503,
        "maintenance",
        "Mise à jour de votre espace en cours : réessayez dans quelques minutes.",
        headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
    )
