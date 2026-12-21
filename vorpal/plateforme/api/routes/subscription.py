"""Abonnement de l'entreprise de la session (brique C7) : date d'échéance, grâce et rappels.

Lecture seule, réservée à ``plateforme.subscription`` (le propriétaire, annexe A). L'entreprise est celle de
la SESSION (R5) : aucun identifiant n'est accepté. Aucun prix ni paiement : l'administrateur Vorpal gère les
échéances à la main (cahier §5.6) ; cette route ne modifie rien.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from vorpal.plateforme.api.deps import (
    Access,
    ApiServices,
    control_db,
    get_services,
    require_permission,
)
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.api.schemas.subscription import SubscriptionOut
from vorpal.plateforme.api.subscription_view import describe

router = APIRouter(prefix="/subscription", tags=["Abonnement"])

SUBSCRIPTION = require_permission("plateforme.subscription")


@router.get(
    "",
    summary="Abonnement de l'entreprise de la session",
    description=(
        "Statut effectif (aujourd'hui, jour UTC), échéance, fin de la grâce et rappel (15 puis 7 jours). "
        "En lecture seule (`grace`), toute écriture est refusée (403 `subscription_read_only`) ; suspendu "
        "ou résilié : 403 `company_suspended`."
    ),
    responses=contract(SubscriptionOut),
)
def get_subscription(
    access: Annotated[Access, Depends(SUBSCRIPTION)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> JSONResponse:
    gate = services.subscription_gate
    entreprise_id = access.tenant.entreprise_id
    return JSONResponse(describe(gate.effective(db, entreprise_id), gate.state(db, entreprise_id)))
