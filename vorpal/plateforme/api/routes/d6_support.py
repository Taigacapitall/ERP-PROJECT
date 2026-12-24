"""Aides communes aux routes de D6 (profil de l'entreprise et utilisateurs).

- ``actor_of`` : l'acteur est construit depuis la garde (entreprise et droits de la SESSION, R5) ;
- ``mirror_audit`` : copie de la trace dans l'audit chaîné de l'entreprise (G1), APRÈS le commit.
  Le journal de contrôle (écrit dans la même transaction que le changement) reste la trace qui
  fait foi ; un échec de la copie est journalisé et ne défait jamais le changement ;
- ``etag_headers`` / ``expected_version`` : ETag et ``If-Match`` (D3).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request

from vorpal.plateforme.api.concurrency import etag_for, parse_if_match
from vorpal.plateforme.api.context import current_request_id
from vorpal.plateforme.api.deps import Access, ApiServices, get_services
from vorpal.plateforme.control.team import Actor
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.rbac import OWNER_CODE

_log = logging.getLogger("vorpal.plateforme.api")

ServicesDep = Annotated[ApiServices, Depends(get_services)]


def actor_of(access: Access, services: ApiServices) -> Actor:
    return Actor(
        id=access.principal.utilisateur_id,
        permissions=access.user.effective_permissions(),
        known=services.known,
        is_owner=any(role.name == OWNER_CODE for role in access.user.roles),
        request_id=current_request_id(),
        support=access.principal.operateur_vorpal,
    )


def now_of(services: ApiServices) -> datetime:
    return as_utc(services.sessions.clock())


def expected_version(request: Request, *, required: bool) -> int | None:
    return parse_if_match(request.headers.get("If-Match"), required=required)


def etag_headers(version: int) -> dict[str, str]:
    return {"ETag": etag_for(version)}


def mirror_audit(
    access: Access,
    *,
    action: str,
    entity: str,
    entity_id: str,
    before: dict[str, object],
    after: dict[str, object],
) -> None:
    # C5 : une action du support est signée « support:<courriel> ».
    who = (
        access.user.username
        if access.principal.operateur_vorpal
        else access.principal.utilisateur_id
    )
    try:
        access.tenant.audit.record(
            who, action, entity, entity_id, before=before, after=after
        )
    except Exception:
        _log.exception("D6 : copie dans l'audit de l'entreprise impossible (journal de contrôle écrit).")
