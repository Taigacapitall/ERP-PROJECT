"""Utilisateurs de l'entreprise (brique D6) : liste, création, rôle, désactivation, mot de passe.

Toutes les routes exigent ``plateforme.users`` ; l'entreprise est celle de la SESSION (R5) et les
corps refusent tout champ inconnu (jamais d'``entreprise_id``). Un utilisateur d'une autre
entreprise, ou inexistant, reçoit la même réponse 404 ``user_not_found``.

- ``GET /users`` : liste paginée par curseur (D3), champs explicites ; filtres ``actif`` et ``role`` ;
  tris ``email``, ``nom``, ``id``. La liste d'une entreprise est bornée par son nombre de membres :
  elle est lue entière puis découpée (le curseur est lié à l'entreprise, au tri et aux filtres).
- ``POST /users`` : crée un NOUVEAU compte (mot de passe temporaire rendu UNE seule fois).
  ``Idempotency-Key`` facultatif : le rejeu rend la même ressource SANS le mot de passe (il n'est
  jamais stocké dans ``cles_idempotence``).
- ``PUT /users/{id}/role``, ``POST /users/{id}/deactivate|reactivate`` : ``If-Match`` obligatoire.
- ``POST /users/{id}/reset-password`` : mot de passe temporaire rendu UNE fois ; AUCUNE
  ``Idempotency-Key`` (la réponse contient un secret) ; ``If-Match`` facultatif.
- Aucune réponse ne contient d'empreinte de mot de passe, de secret TOTP, de jeton de session.

Codes d'erreur : ``user_not_found`` (404), ``role_not_found`` (404), ``user_exists`` (409),
``last_owner`` (409), ``self_change`` (409), ``user_shared`` (409), ``user_disabled`` (409),
``role_forbidden`` (403), ``version_conflict`` (412), ``precondition_required`` (428).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cmp_to_key
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from vorpal.plateforme.api.deps import Access, ApiServices, control_db, require_permission
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.filters import parse_list_query
from vorpal.plateforme.api.idempotency import (
    REPLAYED_HEADER,
    Claim,
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
    request_fingerprint,
)
from vorpal.plateforme.api.pagination import (
    KIND_BOOL,
    KIND_ID,
    KIND_STRING,
    CursorCodec,
    effective_sort,
    paginate,
)
from vorpal.plateforme.api.routes.d6_support import (
    ServicesDep,
    actor_of,
    etag_headers,
    expected_version,
    mirror_audit,
    now_of,
)
from vorpal.plateforme.api.schemas.declare import (
    CONFLICT,
    IF_MATCH_OPTIONAL,
    IF_MATCH_REQUIRED,
    LISTING,
    contract,
)
from vorpal.plateforme.api.schemas.members import (
    MemberCreatedOut,
    MemberDetailOut,
    MemberPage,
    MemberPasswordResetOut,
    RoleList,
)
from vorpal.plateforme.control import team
from vorpal.plateforme.control.team import Member, MemberResult
from vorpal.plateforme.security import ratelimit
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.lockout import TooManyAttemptsError

router = APIRouter(tags=["Utilisateurs"])

USERS = require_permission("plateforme.users")
OPTIONAL_KEY = make_idempotency_dependency(required=False)
DbDep = Annotated[Session, Depends(control_db)]
AccessDep = Annotated[Access, Depends(USERS)]

API_BASE = "/api/v1"
# Limitation des actions d'administration sensibles (par administrateur) : 20 créations puis 1 par
# 30 s ; 10 réinitialisations puis 1 par minute.
CREATE_BUCKET = ratelimit.BucketSpec(capacity=20, refill_per_second=1 / 30)
RESET_BUCKET = ratelimit.BucketSpec(capacity=10, refill_per_second=1 / 60)


# -- schémas -------------------------------------------------------------------------------------
class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    nom: str = Field(min_length=1, max_length=200)
    role_id: str = Field(min_length=1, max_length=64, description="Rôle de CETTE entreprise.")


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: str = Field(min_length=1, max_length=64)


# -- sérialisation (liste blanche de champs) -----------------------------------------------------
def _member_json(member: Member) -> dict[str, Any]:
    return {
        "id": member.id,
        "email": member.email,
        "nom": member.nom,
        "role": {"id": member.role_id, "code": member.role_code, "nom": member.role_nom},
        "actif": member.actif,
        "compte_actif": member.compte_actif,
        "must_change_password": member.must_change_password,
        "created_at": iso_utc(as_utc(member.cree_le)),
    }


def _updated_at(member: Member) -> datetime:
    return as_utc(member.modifie_le or member.cree_le)


def _full_json(member: Member) -> dict[str, Any]:
    body = _member_json(member)
    body["version"] = member.version
    body["etag"] = etag_headers(member.version)["ETag"]
    body["updated_at"] = iso_utc(_updated_at(member))
    return body


def _respond(result: MemberResult, status: int = 200) -> JSONResponse:
    return JSONResponse(
        _full_json(result.member), status_code=status, headers=etag_headers(result.member.version)
    )


# -- liste paginée (port D3 sur la base de contrôle, restreint à l'entreprise) ------------------
@dataclass(frozen=True)
class _Field:
    name: str
    kind: str
    ops: frozenset[str]
    sortable: bool
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Meta:
    version: int
    updated_at: datetime
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class _Versioned:
    entity: Member
    meta: _Meta


@dataclass(frozen=True)
class _Listed:
    versioned: _Versioned
    key: tuple[Any, ...]


@dataclass(frozen=True)
class _Page:
    items: Sequence[_Listed]
    has_more: bool


_SORT_VALUE: dict[str, Callable[[Member], str]] = {
    "email": lambda m: m.email,
    "nom": lambda m: m.nom,
    "id": lambda m: m.id,
}


class MemberListPort:
    """Lecture paginée des membres d'UNE entreprise (déjà chargés par ``team.list_members``)."""

    resource = "users"
    default_sort: tuple[tuple[str, bool], ...] = (("email", False),)

    def __init__(self, members: list[Member]) -> None:
        self._members = members

    def fields(self) -> dict[str, _Field]:
        eq = frozenset({"eq"})
        none: frozenset[str] = frozenset()
        return {
            "id": _Field("id", KIND_ID, none, True),
            "email": _Field("email", KIND_STRING, none, True),
            "nom": _Field("nom", KIND_STRING, none, True),
            "actif": _Field("actif", KIND_BOOL, eq, False),
            "role": _Field("role", KIND_STRING, eq, False),
        }

    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, Any]] = (),
        after: Sequence[Any] | None = None,
        include_deleted: bool = False,
    ) -> _Page:
        terms = effective_sort(self.default_sort, sort)
        rows = [m for m in self._members if self._matches(m, filters)]

        def keyof(member: Member) -> tuple[Any, ...]:
            return tuple(_SORT_VALUE[name](member) for name, _ in terms)

        def compare(a: tuple[Any, ...], b: tuple[Any, ...]) -> int:
            for (_, descending), x, y in zip(terms, a, b, strict=True):
                if x != y:
                    return (1 if x > y else -1) * (-1 if descending else 1)
            return 0

        def order(p: tuple[tuple[Any, ...], Member], q: tuple[tuple[Any, ...], Member]) -> int:
            return compare(p[0], q[0])

        keyed = sorted(((keyof(m), m) for m in rows), key=cmp_to_key(order))
        if after is not None:
            marker = tuple(after)
            keyed = [pair for pair in keyed if compare(pair[0], marker) > 0]
        page = keyed[:limit]
        listed = [
            _Listed(_Versioned(m, _Meta(m.version, _updated_at(m))), key) for key, m in page
        ]
        return _Page(listed, len(keyed) > limit)

    @staticmethod
    def _matches(member: Member, filters: Sequence[tuple[str, str, Any]]) -> bool:
        for name, _op, value in filters:
            if name == "actif" and member.actif != value:
                return False
            if name == "role" and member.role_code != value:
                return False
        return True


# -- aides ---------------------------------------------------------------------------------------
def _throttle(db: Session, services: ApiServices, key: str, spec: ratelimit.BucketSpec) -> None:
    decision = ratelimit.consume(db, key, spec, now=now_of(services))
    db.commit()  # le jeton consommé ne doit pas être perdu si la suite échoue
    if not decision.allowed:
        raise TooManyAttemptsError(decision.retry_after)


def _finish(db: Session, access: Access, result: MemberResult, action: str) -> None:
    db.commit()
    if result.changed:
        mirror_audit(
            access, action=action, entity="user", entity_id=result.member.id,
            before=result.before, after=result.after,
        )


# -- routes --------------------------------------------------------------------------------------
@router.get(
    "/users",
    summary="Membres de l'entreprise (curseur)",
    response_model=None,
    responses=contract(MemberPage, errors=LISTING),
)
def list_users(
    request: Request, access: AccessDep, services: ServicesDep, db: DbDep
) -> dict[str, Any]:
    entreprise_id = access.tenant.entreprise_id
    port = MemberListPort(team.list_members(db, entreprise_id))
    query = parse_list_query(request.query_params.multi_items(), port.fields())
    return paginate(
        port, query, codec=CursorCodec(services.cursor_key), entreprise_id=entreprise_id,
        serialize=_member_json,
    )


@router.get(
    "/roles",
    summary="Rôles de l'entreprise et attribuables par l'appelant",
    response_model=None,
    responses=contract(RoleList),
)
def list_roles(access: AccessDep, services: ServicesDep, db: DbDep) -> dict[str, Any]:
    actor = actor_of(access, services)
    items = [
        {
            "id": role.id,
            "code": role.code,
            "nom": role.nom,
            "exige_2fa": role.exige_2fa,
            "assignable": team.can_assign(actor, role),
        }
        for role in team.list_roles(db, access.tenant.entreprise_id)
    ]
    return {"items": items}


@router.get(
    "/users/{user_id}",
    summary="Un membre de l'entreprise",
    responses=contract(MemberDetailOut, etag=True),
)
def get_user(user_id: str, access: AccessDep, db: DbDep) -> JSONResponse:
    member = team.get_member(db, access.tenant.entreprise_id, user_id)
    return JSONResponse(_full_json(member), headers=etag_headers(member.version))


@router.post(
    "/users",
    status_code=201,
    summary="Créer un utilisateur (mot de passe temporaire rendu une fois)",
    responses=contract(
        MemberCreatedOut, status=201, etag=True, location=True, errors=CONFLICT
    ),
)
def create_user(
    body: UserCreate,
    access: AccessDep,
    services: ServicesDep,
    db: DbDep,
    idem: Annotated[IdempotencyRequest, Depends(OPTIONAL_KEY)],
) -> JSONResponse:
    actor = actor_of(access, services)
    entreprise_id = access.tenant.entreprise_id
    _throttle(db, services, f"d6_create:{actor.id}", CREATE_BUCKET)
    store = IdempotencyStore(services.control_engine)
    claim: Claim | None = None
    if idem.key is not None:
        fingerprint = request_fingerprint(
            idem.method, idem.path, idem.query, actor.id, idem.body
        )
        begun = store.begin(
            entreprise_id=entreprise_id, user_id=actor.id, key=idem.key, fingerprint=fingerprint
        )
        if isinstance(begun, StoredResponse):
            replay_headers = {**begun.headers, REPLAYED_HEADER: "true"}
            return JSONResponse(begun.body, status_code=begun.status, headers=replay_headers)
        claim = begun
    try:
        result = team.create_member(
            db, entreprise_id=entreprise_id, actor=actor, email=body.email, nom=body.nom,
            role_id=body.role_id, hasher=services.hasher, now=now_of(services),
        )
        db.commit()
    except BaseException:
        if claim is not None:
            store.release(claim)
        raise
    mirror_audit(
        access, action="user.create", entity="user", entity_id=result.member.id,
        before=result.before, after=result.after,
    )
    full = _full_json(result.member)
    headers = {
        **etag_headers(result.member.version),
        "Location": f"{API_BASE}/users/{result.member.id}",
    }
    if claim is not None:
        # Réponse conservée pour le rejeu : SANS le mot de passe temporaire.
        store.complete(claim, StoredResponse(201, {**full, "temporary_password": None}, headers))
    return JSONResponse(
        {**full, "temporary_password": result.temporary_password}, status_code=201, headers=headers
    )


@router.put(
    "/users/{user_id}/role",
    summary="Changer le rôle d'un membre (If-Match)",
    responses=contract(MemberDetailOut, etag=True, errors=(*IF_MATCH_REQUIRED, 409)),
)
def change_role(
    user_id: str,
    body: RoleChange,
    request: Request,
    access: AccessDep,
    services: ServicesDep,
    db: DbDep,
) -> JSONResponse:
    expected = expected_version(request, required=True)
    result = team.change_role(
        db, entreprise_id=access.tenant.entreprise_id, actor=actor_of(access, services),
        user_id=user_id, role_id=body.role_id, expected_version=expected, now=now_of(services),
    )
    _finish(db, access, result, "user.role_change")
    return _respond(result)


@router.post(
    "/users/{user_id}/deactivate",
    summary="Désactiver un membre (If-Match) : sessions révoquées dans cette entreprise",
    responses=contract(MemberDetailOut, etag=True, errors=(*IF_MATCH_REQUIRED, 409)),
)
def deactivate_user(
    user_id: str, request: Request, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    expected = expected_version(request, required=True)
    result = team.set_member_active(
        db, entreprise_id=access.tenant.entreprise_id, actor=actor_of(access, services),
        user_id=user_id, active=False, expected_version=expected, now=now_of(services),
    )
    _finish(db, access, result, "user.deactivate")
    return _respond(result)


@router.post(
    "/users/{user_id}/reactivate",
    summary="Réactiver un membre (If-Match)",
    responses=contract(MemberDetailOut, etag=True, errors=(*IF_MATCH_REQUIRED, 409)),
)
def reactivate_user(
    user_id: str, request: Request, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    expected = expected_version(request, required=True)
    result = team.set_member_active(
        db, entreprise_id=access.tenant.entreprise_id, actor=actor_of(access, services),
        user_id=user_id, active=True, expected_version=expected, now=now_of(services),
    )
    _finish(db, access, result, "user.reactivate")
    return _respond(result)


@router.post(
    "/users/{user_id}/reset-password",
    summary="Réinitialiser le mot de passe (temporaire, rendu une seule fois)",
    responses=contract(
        MemberPasswordResetOut, etag=True, errors=(*IF_MATCH_OPTIONAL, 409)
    ),
)
def reset_user_password(
    user_id: str, request: Request, access: AccessDep, services: ServicesDep, db: DbDep
) -> JSONResponse:
    actor = actor_of(access, services)
    expected = expected_version(request, required=False)
    _throttle(db, services, f"d6_reset:{actor.id}", RESET_BUCKET)
    result = team.reset_member_password(
        db, entreprise_id=access.tenant.entreprise_id, actor=actor, user_id=user_id,
        expected_version=expected, hasher=services.hasher, now=now_of(services),
    )
    _finish(db, access, result, "user.password_reset")
    body = {**_full_json(result.member), "temporary_password": result.temporary_password}
    return JSONResponse(
        body, headers={**etag_headers(result.member.version), "Cache-Control": "no-store"}
    )
