"""Session, entreprise et droits (brique D2, cahier §7.4, règles R5 et R6).

Dépendances FastAPI de toutes les routes protégées :

- ``require_session()`` : cookie de session valide (B4), CSRF vérifié sur les méthodes non sûres,
  utilisateur actif. Un mot de passe temporaire n'autorise que ce qui le déclare
  (``allow_temporary_password=True``) : changement de mot de passe, ``/me``, déconnexion.
- ``require_company()`` : en plus, l'ENTREPRISE vient de la session (jamais d'un paramètre, R5),
  l'appartenance est relue à chaque requête (une révocation est immédiate), et le contexte de
  l'entreprise est ouvert par ``TenantRuntime.acquire`` (bail rendu en fin de requête). Une entreprise
  suspendue est refusée par C3 (403 ``company_suspended``).
- ``require_permission("module.action")`` : idem, plus la permission (refus par défaut : permission
  non déclarée, utilisateur inactif ou droit absent).

Ces fonctions portent une marque (``guards.GuardSpec``) que ``guards.audit_routes`` relit : aucune
route ne peut être publiée sans garde. Les dépendances sont SYNCHRONES (exécutées dans le pool de fils :
SQLAlchemy et ``TenantRuntime`` sont synchrones).

Les services (base de contrôle, ``TenantRuntime``, hachage...) sont injectés par la composition
(``composition.create_secured_app``) dans ``app.state.services`` : rien n'est ouvert à l'import.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.security import AuthorizationService, User
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.guards import GuardSpec, mark_guard
from vorpal.plateforme.api.maintenance_guard import enforce_maintenance
from vorpal.plateforme.api.pagination import random_cursor_key
from vorpal.plateforme.api.subscription_guard import SubscriptionGate
from vorpal.plateforme.catalog import CatalogEntry
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.models import Utilisateur
from vorpal.plateforme.security import support
from vorpal.plateforme.security.csrf import CSRF_HEADER, csrf_token_for, requires_csrf, verify_csrf
from vorpal.plateforme.security.login import LoginPolicy
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.ratelimit import BucketSpec
from vorpal.plateforme.security.rbac import (
    build_authorization,
    core_user,
    is_allowed,
    known_permissions,
)
from vorpal.plateforme.security.sessions import (
    COOKIE_NAME,
    POSTE_HEADER,
    SessionInfo,
    SessionService,
    clear_cookie_header,
    desktop_id,
    device_revoked_error,
    hash_token,
    poste_revoked,
)
from vorpal.plateforme.security.totp import TotpService
from vorpal.plateforme.tenancy.runtime import TenantContext, TenantRuntime

_PERMISSION = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class ApiServices:
    """Ressources partagées par les dépendances (construites une fois, à la composition)."""

    control_engine: Engine
    runtime: TenantRuntime
    hasher: PasswordService
    sessions: SessionService
    authz: AuthorizationService
    known: frozenset[str]
    totp: TotpService | None = None
    login_policy: LoginPolicy = field(default_factory=LoginPolicy)
    # Changement de mot de passe : 5 essais puis 1 par minute, par utilisateur.
    password_bucket: BucketSpec = field(
        default_factory=lambda: BucketSpec(capacity=5, refill_per_second=1 / 60)
    )
    # D3 : cle de signature des curseurs de pagination (production : `derive_cursor_key(keyring)`).
    cursor_key: bytes = field(default_factory=random_cursor_key, repr=False)
    # E3 : entrées du catalogue (route de navigation). Vide = aucune navigation (échec fermé).
    entries: tuple[CatalogEntry, ...] = field(default=(), repr=False)
    # C7 : contrôle de l'abonnement à chaque requête d'entreprise. Toujours actif : s'il n'est pas fourni,
    # il est construit à partir de l'horloge des sessions (jamais de garde absente par oubli).
    subscriptions: SubscriptionGate | None = None

    def __post_init__(self) -> None:
        if self.subscriptions is None:
            object.__setattr__(self, "subscriptions", SubscriptionGate(clock=self.sessions.clock))

    @property
    def subscription_gate(self) -> SubscriptionGate:
        gate = self.subscriptions
        if gate is None:  # impossible : posé par __post_init__
            raise ApiError(503, "service_unavailable", "Contrôle d'abonnement indisponible.")
        return gate

    @classmethod
    def create(
        cls,
        *,
        control_engine: Engine,
        runtime: TenantRuntime,
        hasher: PasswordService,
        entries: list[CatalogEntry],
        sessions: SessionService | None = None,
        totp: TotpService | None = None,
        login_policy: LoginPolicy | None = None,
        cursor_key: bytes | None = None,
    ) -> ApiServices:
        return cls(
            control_engine=control_engine,
            runtime=runtime,
            hasher=hasher,
            sessions=sessions or SessionService(),
            authz=build_authorization(entries),
            known=known_permissions(entries),
            totp=totp,
            login_policy=login_policy or LoginPolicy(),
            cursor_key=cursor_key or random_cursor_key(),
            entries=tuple(entries),
        )

    def shutdown_hooks(self) -> list[Callable[[], None]]:
        """Fermetures à passer à ``create_app`` : le runtime libère ses moteurs, puis la base de contrôle."""
        return [self.runtime.close, self.control_engine.dispose]


@dataclass(frozen=True)
class Principal:
    """L'utilisateur authentifié par la session (sans entreprise vérifiée)."""

    session: SessionInfo
    token: str = field(repr=False)
    csrf_token: str = field(repr=False)
    utilisateur_id: str = ""
    email: str = ""
    nom: str = ""
    must_change_password: bool = False
    # C5 : opérateur Vorpal (aucune appartenance ; accès par octroi de support seulement).
    operateur_vorpal: bool = False

    @property
    def entreprise_id(self) -> str | None:
        return self.session.entreprise_id


@dataclass(frozen=True, eq=False)
class Access:
    """Utilisateur du Core, contexte de l'entreprise de la session et permission contrôlée."""

    principal: Principal
    user: User
    tenant: TenantContext
    permission: str | None


# -- ressources de la requête --------------------------------------------------------------------
def get_services(request: Request) -> ApiServices:
    services = getattr(request.app.state, "services", None)
    if not isinstance(services, ApiServices):
        raise ApiError(
            503, "service_unavailable", "L'authentification n'est pas configurée sur ce serveur."
        )
    return services


def control_db(services: Annotated[ApiServices, Depends(get_services)]) -> Iterator[Session]:
    """Session SQLAlchemy de la base de contrôle, fermée (annulée si non validée) en fin de requête."""
    with Session(services.control_engine) as db:
        yield db


# -- authentification ------------------------------------------------------------------------------
def authenticate_request(
    request: Request,
    db: Session,
    services: ApiServices,
    *,
    allow_temporary_password: bool = False,
) -> Principal:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise ApiError(401, "session_required", "Connexion requise.")
    info = services.sessions.validate(db, token)
    db.commit()  # la validation peut avoir mis à jour l'activité ou révoqué la session
    _refuse_revoked_poste(request, db, services, token, info)
    if info is None:
        raise ApiError(
            401,
            "session_expired",
            "Session expirée ou invalide : reconnectez-vous.",
            headers={"Set-Cookie": clear_cookie_header()},
        )
    if requires_csrf(request.method) and not verify_csrf(token, request.headers.get(CSRF_HEADER)):
        raise ApiError(403, "csrf_failed", "Jeton CSRF absent ou invalide.")
    user = db.get(Utilisateur, info.utilisateur_id)
    if user is None or not user.actif:
        raise ApiError(401, "session_expired", "Session expirée ou invalide : reconnectez-vous.")
    if user.mot_de_passe_temporaire and not allow_temporary_password:
        raise ApiError(
            403,
            "password_change_required",
            "Vous devez d'abord remplacer votre mot de passe temporaire.",
        )
    request.state.utilisateur_id = user.id  # G5 : identifiants internes pour la ligne d'accès
    request.state.entreprise_id = info.entreprise_id
    return Principal(
        session=info,
        token=token,
        csrf_token=csrf_token_for(token),
        utilisateur_id=user.id,
        email=user.email,
        nom=user.nom,
        must_change_password=user.mot_de_passe_temporaire,
        operateur_vorpal=user.operateur_vorpal,
    )


def _refuse_revoked_poste(
    request: Request,
    db: Session,
    services: ApiServices,
    token: str,
    info: SessionInfo | None,
) -> None:
    """403 ``device_revoked`` : poste de la session ou de la requête révoqué (session fermée comprise).

    Le cookie n'est pas effacé : chaque rejeu depuis ce poste reçoit ainsi le même refus.
    """
    row = db.get(SessionModel, hash_token(token))
    if row is None:
        return
    header = desktop_id(request.headers.get(POSTE_HEADER))
    for poste in {header, row.poste_id} - {None}:
        if poste is not None and poste_revoked(
            db, poste, user_id=row.utilisateur_id, entreprise_id=row.entreprise_id
        ):
            services.sessions.revoke(db, token)
            db.commit()
            raise ApiError(403, "device_revoked", device_revoked_error().message)
    if info is not None and header is not None and row.poste_id is None:
        row.poste_id = header  # session ouverte avant la correction
        db.commit()


def _principal(
    request: Request,
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> Principal:
    return authenticate_request(request, db, services)


def require_session(*, allow_temporary_password: bool = False) -> Callable[..., Principal]:
    """Garde : session valide (sans entreprise). À utiliser comme ``Depends(require_session())``."""

    def dependency(
        request: Request,
        db: Annotated[Session, Depends(control_db)],
        services: Annotated[ApiServices, Depends(get_services)],
    ) -> Principal:
        return authenticate_request(
            request, db, services, allow_temporary_password=allow_temporary_password
        )

    return mark_guard(dependency, GuardSpec("session"))


# -- entreprise et droits -----------------------------------------------------------------------------
def _company_access(permission: str | None) -> Callable[..., Iterator[Access]]:
    def dependency(
        request: Request,
        principal: Annotated[Principal, Depends(_principal)],
        db: Annotated[Session, Depends(control_db)],
        services: Annotated[ApiServices, Depends(get_services)],
    ) -> Iterator[Access]:
        entreprise_id = principal.entreprise_id  # R5 : issue de la SESSION, jamais de la requête
        if entreprise_id is None:
            raise ApiError(403, "company_required", "Aucune entreprise n'est active dans cette session.")
        if principal.operateur_vorpal:  # C5 : jamais le chemin des membres pour un opérateur
            yield from _support_access(request, db, services, principal, entreprise_id, permission)
            return
        user = core_user(db, principal.utilisateur_id, entreprise_id, services.known)
        if not user.is_active:
            raise ApiError(403, "company_forbidden", "Accès à cette entreprise refusé.")
        # C4 : mise à jour en cours = 503 pour cette entreprise (la session reste valide).
        enforce_maintenance(db, entreprise_id, services.runtime)
        # C7 : abonnement (suspendu = refusé ; grâce = lecture seule). Après l'appartenance, avant la permission.
        services.subscription_gate.enforce(db, entreprise_id, request.method)
        if permission is not None and not is_allowed(services.authz, user, permission):
            raise ApiError(
                403,
                "permission_denied",
                "Vous n'avez pas la permission d'effectuer cette action.",
                extra={"permission": permission},
            )
        with services.runtime.acquire(entreprise_id) as tenant:
            yield Access(principal=principal, user=user, tenant=tenant, permission=permission)

    return dependency


# -- accès de support (C5) ----------------------------------------------------------------------------
_EXPORT_PATH = re.compile(r"/export([./_-]|$)")


def _support_access(
    request: Request,
    db: Session,
    services: ApiServices,
    principal: Principal,
    entreprise_id: str,
    permission: str | None,
) -> Iterator[Access]:
    """Octroi relu à chaque requête, abonnement, puis UNE entrée d'audit AVANT tout traitement.

    Les refus qui suivent (lecture seule, permission) sont donc tracés aussi. Si l'écriture de l'entrée
    échoue, l'erreur remonte : la requête échoue.
    """
    try:
        grant = support.resolve_access(
            db, principal.utilisateur_id, entreprise_id, services.sessions.clock()
        )
    except support.SupportDeniedError as exc:
        raise ApiError(403, exc.code, exc.message) from exc
    user = support.support_user(
        principal.utilisateur_id, principal.email, services.known, write=grant.write
    )
    method = request.method
    enforce_maintenance(db, entreprise_id, services.runtime)  # C4 : la maintenance vaut aussi pour le support
    services.subscription_gate.enforce(db, entreprise_id, method)
    with services.runtime.acquire(entreprise_id) as tenant:
        tenant.audit.record(
            user.username,
            "SUPPORT_ACCESS",
            "support_access",
            grant.grant_id,
            after={"method": method, "path": request.url.path, "ecriture": grant.write},
        )
        if not grant.write and (requires_csrf(method) or _EXPORT_PATH.search(request.url.path)):
            raise ApiError(
                403, "support_read_only", "L'accès de support en cours est en lecture seule."
            )
        if permission is not None and not is_allowed(services.authz, user, permission):
            raise ApiError(
                403,
                "permission_denied",
                "Vous n'avez pas la permission d'effectuer cette action.",
                extra={"permission": permission},
            )
        yield Access(principal=principal, user=user, tenant=tenant, permission=permission)


def require_company() -> Callable[..., Iterator[Access]]:
    """Garde : appartenance active à l'entreprise de la session, contexte ouvert (sans permission)."""
    return mark_guard(_company_access(None), GuardSpec("company"))


def require_permission(permission: str) -> Callable[..., Iterator[Access]]:
    """Garde : comme ``require_company`` plus la permission ``module.action`` (ex. ``ventes.view``)."""
    if not _PERMISSION.fullmatch(permission):
        raise ValueError(f"Permission invalide : {permission!r} (attendu : module.action).")
    return mark_guard(_company_access(permission), GuardSpec("permission", permission))
