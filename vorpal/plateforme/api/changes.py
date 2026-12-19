"""Flux de changements (brique D7) : ``GET /api/v1/changes``.

Un client synchronisé rend le curseur reçu (``since``) et obtient, dans l'ordre de ``seq``, la liste
des entités modifiées ou supprimées depuis. Une entrée est un POINTEUR (type, id, opération, version,
horodatages, ``href`` de lecture D5), jamais le contenu : le client relit l'entité par sa route de
lecture. Voir docs/api/D7_FLUX_CHANGEMENTS.md (protocole complet) et ADR-021.

Sécurité (D2) : session valide, entreprise DE LA SESSION (jamais d'un paramètre), contexte ouvert par
``TenantRuntime``. Chaque type d'entité est servi seulement si son module tourne pour l'entreprise ET si
l'utilisateur détient la permission de lecture déclarée dans ``change_entities.json`` ; sans aucune
permission utile : 403 ``permission_denied``. Le curseur est signé (``CursorCodec`` de D3), lié à
l'entreprise et à l'empreinte des types visibles : si les droits ou les modules changent, il est refusé
(410 ``cursor_expired``, raison ``scope_changed``).

Codes d'erreur : ``invalid_cursor`` (400), ``permission_denied`` (403), ``cursor_expired`` (410),
``changes_not_ready`` (503).
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_company
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.pagination import (
    DEFAULT_PAGE_SIZE,
    KIND_ID,
    MAX_PAGE_SIZE,
    CursorCodec,
    invalid_cursor,
)
from vorpal.plateforme.api.schemas.changes import ChangePage
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.audit.changes import (
    ChangesError,
    TrackedEntity,
    load_entities,
    read_changes,
    stale_reason,
    tracked_types,
)
from vorpal.plateforme.security.rbac import is_allowed

router = APIRouter(tags=["Changements"])
COMPANY = require_company()

RESOURCE = "changes"
_QUERY_HASH = "v1"  # périmètre et génération de purge sont dans la CLÉ du curseur (voir _decode)
_ENTITIES: tuple[TrackedEntity, ...] = load_entities()  # échoue au démarrage si le JSON est invalide

RESYNC_ACTION = "full_resync"
_EXPIRED_DETAIL = {
    "horizon": (
        "Le curseur est trop ancien : des suppressions ont été purgées du journal. "
        "Repartez d'une synchronisation complète (sans « since »)."
    ),
    "scope_changed": (
        "Vos droits ou les modules actifs ont changé : ce curseur n'est plus valable. "
        "Repartez d'une synchronisation complète (sans « since »)."
    ),
    "ahead": (
        "Le curseur est en avance sur le journal de cette entreprise. "
        "Repartez d'une synchronisation complète (sans « since »)."
    ),
}


def _expired(reason: str) -> ApiError:
    return ApiError(
        410,
        "cursor_expired",
        _EXPIRED_DETAIL[reason],
        extra={"reason": reason, "action": RESYNC_ACTION},
    )


def _scope_fingerprint(types: list[str]) -> str:
    return hashlib.sha256("|".join(sorted(types)).encode("utf-8")).hexdigest()[:16]


def _decode(since: str, codec: CursorCodec, access: Access, scope: str) -> tuple[int, int]:
    """(position ``seq``, génération de purge) d'un curseur valide pour cette entreprise et ce périmètre."""
    seq_text, cursor_scope, generation_text = codec.decode(
        since,
        entreprise_id=access.tenant.entreprise_id,
        resource=RESOURCE,
        query_hash=_QUERY_HASH,
        kinds=[KIND_ID, KIND_ID, KIND_ID],
    )
    if not (
        isinstance(seq_text, str)
        and isinstance(cursor_scope, str)
        and isinstance(generation_text, str)
        and seq_text.isdigit()
        and generation_text.isdigit()
    ):
        raise invalid_cursor()
    if cursor_scope != scope:  # le curseur est authentique, mais d'un autre périmètre de visibilité
        raise _expired("scope_changed")
    return int(seq_text), int(generation_text)


@router.get(
    "/changes",
    summary="Flux des changements (pointeurs) depuis un curseur",
    response_model=None,
    responses=contract(ChangePage, errors=(400, 410)),
)
def list_changes(
    access: Annotated[Access, Depends(COMPANY)],
    services: Annotated[ApiServices, Depends(get_services)],
    since: Annotated[
        str | None, Query(max_length=2048, description="Curseur reçu de la page précédente.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    allowed = [e for e in _ENTITIES if is_allowed(services.authz, access.user, e.permission)]
    if not allowed:
        raise ApiError(
            403,
            "permission_denied",
            "Vous n'avez pas la permission d'effectuer cette action.",
            extra={"permissions": sorted({e.permission for e in _ENTITIES})},
        )
    tenant = access.tenant
    visible = [
        e
        for e in allowed  # module absent ou arrêté : aucune entrée divulguée
        if e.module in tenant.modules and tenant.module_states.get(e.module) == "RUNNING"
    ]
    types = [e.entity_type for e in visible]
    scope = _scope_fingerprint(types)
    codec = CursorCodec(services.cursor_key)
    after, generation = _decode(since, codec, access, scope) if since is not None else (0, None)
    not_ready = ApiError(
        503,
        "changes_not_ready",
        "Le flux de changements n'est pas installé pour cette entreprise "
        "(l'exploitation doit exécuter scripts/d7_migrate_tenants.py).",
    )
    try:
        installed = tracked_types(tenant.engine)
        page = read_changes(tenant.engine, after=after, types=types, limit=limit)
    except ChangesError as exc:
        raise not_ready from exc
    if not set(types) <= installed:  # un module actif dont le suivi n'est pas posé : jamais de trou muet
        raise not_ready
    if generation is not None:  # sans « since » : synchronisation complète, aucun curseur à juger
        reason = stale_reason(after=after, generation=generation, page=page)
        if reason is not None:
            raise _expired(reason)
    by_type = {e.entity_type: e for e in visible}
    items = [
        {
            "seq": entry.seq,
            "entity_type": entry.entity_type,
            "id": entry.entity_id,
            "op": entry.op,
            "version": entry.version,
            "updated_at": iso_utc(entry.updated_at),
            "deleted_at": iso_utc(entry.deleted_at) if entry.deleted_at is not None else None,
            "href": by_type[entry.entity_type].href(entry.entity_id),
        }
        for entry in page.entries
    ]
    next_cursor = codec.encode(
        entreprise_id=tenant.entreprise_id,
        resource=RESOURCE,
        query_hash=_QUERY_HASH,
        key=[str(page.next_seq), scope, str(page.generation)],
    )
    return {"items": items, "next_cursor": next_cursor, "has_more": page.has_more}
