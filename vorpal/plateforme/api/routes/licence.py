"""Jeton de licence d'un poste de bureau (brique J6, ADR-059).

L'entreprise est celle de la SESSION (R5). ``require_company`` applique C7 : suspendue ou résiliée, la
route répond 403 ``company_suspended`` et le poste passe en lecture seule. En grâce, le jeton est émis
avec le statut ``lecture_seule``. Méthode GET pour rester accessible en lecture seule.
"""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.plateforme.api.deps import (
    Access,
    ApiServices,
    control_db,
    get_services,
    require_company,
)
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.api.schemas.licence import LicenceOut
from vorpal.plateforme.control.models import Appareil, Entreprise
from vorpal.plateforme.tenancy.licence import (
    LicenceStatus,
    expiry,
    load_private_key,
    offline_days,
    sign_token,
)

router = APIRouter(prefix="/licence", tags=["Licence"])

COMPANY = require_company()


def _device(db: Session, user_id: str, device_id: str) -> bool:
    """Enregistre le poste et dit s'il est révoqué (pour n'importe lequel de ses utilisateurs)."""
    rows = db.scalars(select(Appareil).where(Appareil.device_id == device_id)).all()
    revoked = any(row.revoque_le is not None for row in rows)
    if not any(row.utilisateur_id == user_id for row in rows):
        db.add(Appareil(utilisateur_id=user_id, device_id=device_id, libelle="Poste de bureau"))
        try:
            db.commit()
        except IntegrityError:  # deux demandes simultanées : la ligne existe déjà
            db.rollback()
    return revoked


@router.get(
    "",
    summary="Jeton de licence signé du poste de bureau",
    description="503 `licence_unavailable` si le serveur n'a pas de clé de signature.",
    responses=contract(LicenceOut),
)
def get_licence(
    access: Annotated[Access, Depends(COMPANY)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
    appareil: Annotated[str, Query(pattern=r"^bureau-[0-9a-f]{32}$")],
) -> JSONResponse:
    if access.principal.operateur_vorpal:
        raise ApiError(403, "company_forbidden", "Aucune licence pour un accès de support.")
    key = load_private_key(os.environ)
    if key is None:
        raise ApiError(503, "licence_unavailable", "La signature des licences n'est pas configurée.")
    company_id = access.tenant.entreprise_id
    effective = services.subscription_gate.effective(db, company_id)
    state = services.subscription_gate.state(db, company_id)
    company = db.get(Entreprise, company_id)
    revoked = _device(db, access.principal.utilisateur_id, appareil)
    status: LicenceStatus = "revoque" if revoked else "lecture_seule" if effective.read_only else "ok"
    issued = services.sessions.clock()
    due = state.echeance_le if state is not None and status == "ok" else None
    token = sign_token(
        key,
        company_id=company_id,
        device_id=appareil,
        issued=issued,
        expires=expiry(issued, offline_days(os.environ), due),
        status=status,
        modules=(company.modules_actifs or []) if company is not None else [],
    )
    return JSONResponse({"jeton": token})
