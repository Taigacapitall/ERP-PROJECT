"""Jeton de licence d'un poste de bureau (brique J6, ADR-059).

L'entreprise est celle de la SESSION (R5). ``require_company`` applique C7 : suspendue ou résiliée, la
route répond 403 ``company_suspended`` et le poste passe en lecture seule. En grâce, le jeton est émis
avec le statut ``lecture_seule``. Méthode GET pour rester accessible en lecture seule.
"""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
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
    require_permission,
)
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.routes.d6_support import (
    ServicesDep,
    actor_of,
    mirror_audit,
    now_of,
)
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.api.schemas.licence import DeviceList, DeviceRevokedOut, LicenceOut
from vorpal.plateforme.control import team
from vorpal.plateforme.control.models import Appareil, Entreprise
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.tenancy.licence import (
    LicenceStatus,
    expiry,
    load_private_key,
    offline_days,
    sign_token,
)

router = APIRouter(prefix="/licence", tags=["Licence"])

COMPANY = require_company()
USERS = require_permission("plateforme.users")
DEVICE_PATTERN = r"^bureau-[0-9a-f]{32}$"


def _device(db: Session, company_id: str, user_id: str, device_id: str) -> bool:
    """Enregistre le poste et dit s'il est révoqué pour un membre de CETTE entreprise."""
    members = team.device_rows(db, company_id, device_id)
    revoked = any(row.revoque_le is not None for row, _user, _role in members)
    rows = db.scalars(select(Appareil).where(Appareil.device_id == device_id)).all()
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
    revoked = _device(db, company_id, access.principal.utilisateur_id, appareil)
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


@router.get(
    "/appareils",
    summary="Postes de bureau de l'entreprise",
    responses=contract(DeviceList),
)
def list_devices(
    access: Annotated[Access, Depends(USERS)],
    db: Annotated[Session, Depends(control_db)],
) -> JSONResponse:
    found: dict[str, dict[str, object]] = {}
    emails: dict[str, list[str]] = {}
    for row, user, _role in team.device_rows(db, access.tenant.entreprise_id):
        item = found.setdefault(row.device_id, {"appareil": row.device_id, "revoque_le": None})
        emails.setdefault(row.device_id, []).append(user.email)
        if row.revoque_le is not None:
            item["revoque_le"] = iso_utc(as_utc(row.revoque_le))
    return JSONResponse(
        {"items": [{**item, "utilisateurs": emails[key]} for key, item in found.items()]}
    )


@router.post(
    "/appareils/{appareil}/revoke",
    summary="Révoquer un poste de bureau",
    description=(
        "Effet à la prochaine vérification du poste, au plus tard à l'expiration de son jeton. "
        "Codes : `device_not_found` (404), `user_shared` (409), `role_forbidden` (403)."
    ),
    responses=contract(DeviceRevokedOut, errors=(409,)),
)
def revoke_device(
    appareil: Annotated[str, Path(pattern=DEVICE_PATTERN)],
    access: Annotated[Access, Depends(USERS)],
    services: ServicesDep,
    db: Annotated[Session, Depends(control_db)],
) -> JSONResponse:
    changed = team.revoke_device(
        db,
        entreprise_id=access.tenant.entreprise_id,
        actor=actor_of(access, services),
        device_id=appareil,
        now=now_of(services),
    )
    db.commit()
    if changed:
        mirror_audit(
            access, action="device.revoke", entity="device", entity_id=appareil,
            before={"revoque": False}, after={"revoque": True},
        )
    return JSONResponse({"appareil": appareil, "revoque": True})
