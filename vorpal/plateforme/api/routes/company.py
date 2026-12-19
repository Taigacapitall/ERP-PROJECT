"""Profil de l'entreprise (brique D6) : nom, NIF, RCCM et adresse, éditables par ``plateforme.company``.

- L'entreprise est celle de la SESSION (R5) : aucun identifiant d'entreprise n'est accepté ;
  le corps refuse tout champ inconnu (``slug``, ``statut``, ``entreprise_id``...).
- Lecture : ``ETag`` ``"v<n>"`` ; modification : ``If-Match`` OBLIGATOIRE (428 sinon, 412 si la
  version a changé). Un champ absent est conservé ; ``null`` ou ``""`` vide NIF, RCCM et adresse
  (le nom ne se vide pas).
- Formats de NIF et RCCM : longueur et jeu de caractères seulement, ``A_VALIDER`` (aucune règle
  fiscale inventée). Chaque modification est tracée (journal de contrôle + audit de l'entreprise).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from vorpal.plateforme.api.deps import Access, control_db, require_permission
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.routes.d6_support import (
    ServicesDep,
    actor_of,
    etag_headers,
    expected_version,
    mirror_audit,
    now_of,
)
from vorpal.plateforme.api.schemas.company import CompanyProfileOut
from vorpal.plateforme.api.schemas.declare import IF_MATCH_REQUIRED, contract
from vorpal.plateforme.control import team
from vorpal.plateforme.security.clock import as_utc

router = APIRouter(prefix="/company", tags=["Entreprise"])

COMPANY = require_permission("plateforme.company")
DbDep = Annotated[Session, Depends(control_db)]


class CompanyPatch(BaseModel):
    """Champs fournis seulement ; la validation fine (formats) est faite côté serveur."""

    model_config = ConfigDict(extra="forbid")

    nom: str | None = Field(default=None, max_length=1000)
    nif: str | None = Field(default=None, max_length=1000)
    rccm: str | None = Field(default=None, max_length=1000)
    adresse: str | None = Field(default=None, max_length=5000)


def _json(profile: team.CompanyProfile) -> dict[str, Any]:
    return {
        "id": profile.id,
        "slug": profile.slug,
        "nom": profile.nom,
        "statut": profile.statut,
        "nif": profile.nif,
        "rccm": profile.rccm,
        "adresse": profile.adresse,
        "version": profile.version,
        "etag": etag_headers(profile.version)["ETag"],
        "updated_at": iso_utc(as_utc(profile.modifie_le)),
    }


@router.get(
    "",
    summary="Profil de l'entreprise de la session",
    responses=contract(CompanyProfileOut, etag=True),
)
def get_company(access: Annotated[Access, Depends(COMPANY)], db: DbDep) -> JSONResponse:
    profile = team.get_company(db, access.tenant.entreprise_id)
    return JSONResponse(_json(profile), headers=etag_headers(profile.version))


@router.patch(
    "",
    summary="Modifier le profil de l'entreprise",
    description=(
        "`If-Match` obligatoire. Codes : `invalid_company_field` (422), `precondition_required` "
        "(428), `version_conflict` (412, en-tête `ETag` de la version courante)."
    ),
    responses=contract(CompanyProfileOut, etag=True, errors=IF_MATCH_REQUIRED),
)
def patch_company(
    body: CompanyPatch,
    request: Request,
    access: Annotated[Access, Depends(COMPANY)],
    services: ServicesDep,
    db: DbDep,
) -> JSONResponse:
    expected = expected_version(request, required=True)
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    result = team.update_company(
        db,
        entreprise_id=access.tenant.entreprise_id,
        actor=actor_of(access, services),
        changes=changes,
        expected_version=expected,
        now=now_of(services),
    )
    db.commit()
    if result.changed:
        mirror_audit(
            access, action="company.update", entity="company",
            entity_id=access.tenant.entreprise_id, before=result.before, after=result.after,
        )
    return JSONResponse(_json(result.profile), headers=etag_headers(result.profile.version))
