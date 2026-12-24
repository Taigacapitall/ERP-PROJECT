"""Accès de support de Vorpal, côté entreprise (brique C5, cahier §5.4).

L'entreprise est celle de la SESSION (R5) et toute requête filtre par ``entreprise_id`` (R6). Le support
ne détient jamais ``plateforme.support`` : il ne peut ni s'accorder ni prolonger un accès. Accorder et
rallumer sont réservés au propriétaire.

En lecture seule d'abonnement (C7), les écritures sont refusées ici comme partout ; la révocation reste
possible côté exploitation (``scripts/c5_support.py revoquer``).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.plateforme.api.context import current_request_id
from vorpal.plateforme.api.deps import Access, control_db, require_permission
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.routes.d6_support import ServicesDep, mirror_audit, now_of
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.api.schemas.support import SupportGrantOut, SupportOut
from vorpal.plateforme.control import team
from vorpal.plateforme.control.models import Entreprise, OctroiSupport, Utilisateur
from vorpal.plateforme.security import support
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.rbac import OWNER_CODE

router = APIRouter(prefix="/support", tags=["Support"])

SUPPORT = require_permission("plateforme.support")
AccessDep = Annotated[Access, Depends(SUPPORT)]
DbDep = Annotated[Session, Depends(control_db)]
_LIMIT = 100


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    autorise: bool = Field(strict=True)


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    beneficiaire: str = Field(min_length=3, max_length=254, description="Courriel de l'opérateur.")
    motif: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    duree_secondes: int = Field(ge=1, strict=True, description="259200 (72 h) au plus.")
    ecriture: bool = Field(default=False, strict=True)


def _require_owner(access: Access) -> None:
    if not any(role.name == OWNER_CODE for role in access.user.roles):
        raise ApiError(
            403,
            "permission_denied",
            "Réservé au propriétaire de l'entreprise.",
            extra={"permission": "plateforme.support"},
        )


def _company(db: Session, entreprise_id: str) -> Entreprise:
    row = db.get(Entreprise, entreprise_id, populate_existing=True)
    if row is None:
        raise ApiError(404, "company_not_found", "Entreprise introuvable.")
    return row


def _email(db: Session, user_id: str) -> str:
    return db.scalar(select(Utilisateur.email).where(Utilisateur.id == user_id)) or ""


def _grant_json(db: Session, grant: OctroiSupport, *, allowed: bool, now: datetime) -> dict[str, Any]:
    revoked = None if grant.revoque_le is None else iso_utc(as_utc(grant.revoque_le))
    return {
        "id": grant.id,
        "beneficiaire": _email(db, grant.beneficiaire_id),
        "accorde_par": _email(db, grant.accorde_par),
        "motif": grant.motif,
        "ecriture": grant.ecriture,
        "debut_le": iso_utc(as_utc(grant.debut_le)),
        "fin_le": iso_utc(as_utc(grant.fin_le)),
        "revoque_le": revoked,
        "actif": allowed and revoked is None and as_utc(grant.debut_le) <= now < as_utc(grant.fin_le),
    }


def _overview(db: Session, entreprise_id: str, now: datetime) -> dict[str, Any]:
    allowed = _company(db, entreprise_id).support_autorise
    grants = db.scalars(
        select(OctroiSupport)
        .where(OctroiSupport.entreprise_id == entreprise_id)
        .order_by(OctroiSupport.debut_le.desc(), OctroiSupport.id)
        .limit(_LIMIT)
    ).all()
    return {
        "autorise": allowed,
        "duree_max_secondes": int(support.MAX_DURATION.total_seconds()),
        "operateurs": [{"email": u.email, "nom": u.nom} for u in support.list_operators(db)],
        "octrois": [_grant_json(db, g, allowed=allowed, now=now) for g in grants],
    }


@router.get("", summary="Accès de support de l'entreprise", responses=contract(SupportOut))
def get_support(access: AccessDep, services: ServicesDep, db: DbDep) -> JSONResponse:
    return JSONResponse(_overview(db, access.tenant.entreprise_id, now_of(services)))


@router.put(
    "/switch",
    summary="Autoriser ou couper l'accès de support",
    description="Couper révoque tous les octrois en cours ; rallumer n'en restaure aucun.",
    responses=contract(SupportOut),
)
def put_switch(
    body: SwitchIn, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    if body.autorise:
        _require_owner(access)
    company_id = access.tenant.entreprise_id
    now = now_of(services)
    team.lock_company(db, company_id, now)  # sérialise avec un octroi simultané
    company = _company(db, company_id)
    before = company.support_autorise
    company.support_autorise = body.autorise
    revoked = 0 if body.autorise else support.revoke_grants(db, entreprise_id=company_id, now=now)
    support.journal(
        db, access.principal.utilisateur_id, company_id, "support.switch",
        {"autorise": body.autorise, "octrois_revoques": revoked, "request_id": current_request_id()},
    )
    db.commit()
    mirror_audit(
        access, action="support.switch", entity="support", entity_id=company_id,
        before={"autorise": before}, after={"autorise": body.autorise, "octrois_revoques": revoked},
    )
    return JSONResponse(_overview(db, company_id, now))


@router.post(
    "/grants",
    status_code=201,
    summary="Accorder un accès de support (72 h au plus)",
    description="Codes : `support_disabled` (403), `grant_too_long` et `invalid_operator` (422).",
    responses=contract(SupportGrantOut, status=201),
)
def post_grant(
    body: GrantIn, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    _require_owner(access)
    if body.duree_secondes > support.MAX_DURATION.total_seconds():
        raise ApiError(422, "grant_too_long", "Un octroi dure 72 heures au plus.")
    company_id = access.tenant.entreprise_id
    now = now_of(services)
    team.lock_company(db, company_id, now)
    if _company(db, company_id).support_autorise is not True:
        error = support.disabled_error()
        raise ApiError(403, error.code, error.message)
    operator = support.find_operator(db, body.beneficiaire)
    if operator is None:
        raise ApiError(422, "invalid_operator", "Ce compte n'est pas un opérateur de support.")
    grant = support.create_grant(
        db,
        entreprise_id=company_id,
        granted_by=access.principal.utilisateur_id,
        operator_id=operator.id,
        reason=body.motif,
        duration=timedelta(seconds=body.duree_secondes),
        write=body.ecriture,
        now=now,
        request_id=current_request_id(),
    )
    out = _grant_json(db, grant, allowed=True, now=now)
    db.commit()
    mirror_audit(
        access, action="support.grant", entity="support_access", entity_id=out["id"],
        before={},
        after={k: out[k] for k in ("beneficiaire", "motif", "ecriture", "debut_le", "fin_le")},
    )
    return JSONResponse(out, status_code=201)


@router.delete(
    "/grants/{grant_id}",
    summary="Révoquer un accès de support",
    description="Effet à la requête suivante du support. Code : `grant_not_found` (404).",
    responses=contract(SupportGrantOut),
)
def delete_grant(
    grant_id: str, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    company_id = access.tenant.entreprise_id
    now = now_of(services)
    grant = db.scalar(
        select(OctroiSupport).where(
            OctroiSupport.id == grant_id, OctroiSupport.entreprise_id == company_id
        )
    )
    if grant is None:
        raise ApiError(404, "grant_not_found", "Octroi introuvable.")
    changed = grant.revoque_le is None
    if changed:
        grant.revoque_le = now
        support.journal(
            db, access.principal.utilisateur_id, company_id, "support.revoke",
            {"octroi": grant.id, "request_id": current_request_id()},
        )
    out = _grant_json(db, grant, allowed=_company(db, company_id).support_autorise, now=now)
    db.commit()
    if changed:
        mirror_audit(
            access, action="support.revoke", entity="support_access", entity_id=grant_id,
            before={}, after={"revoque_le": out["revoque_le"]},
        )
    return JSONResponse(out)
