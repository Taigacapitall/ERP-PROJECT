"""Authentification (brique D2) : connexion, déconnexion, ``/me``, changement d'entreprise et de mot de passe.

- Le jeton de session n'existe que dans le cookie ``__Host-vorpal_session`` (HttpOnly, Secure,
  SameSite=Lax) ; la réponse ne le contient jamais. Le jeton CSRF (dérivé de la session) est rendu à
  la connexion et par ``/me`` ; le client le renvoie dans ``X-CSRF-Token`` sur les méthodes non sûres.
- L'entreprise de la session est décidée par le SERVEUR : ``entreprise`` (slug) est un choix parmi les
  appartenances de l'utilisateur, vérifié après le mot de passe ; sans slug, l'unique appartenance
  active est retenue. Aucun identifiant d'entreprise n'est accepté (corps ``extra="forbid"``).
- Adresse du client : ``request.client.host``. Derrière un répartiteur de charge, lancer uvicorn avec
  ``--proxy-headers --forwarded-allow-ips`` (G6), sinon toutes les requêtes partagent une adresse.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.api.deps import (
    ApiServices,
    Principal,
    control_db,
    get_services,
    require_session,
)
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.schemas.subscription import SubscriptionNotice
from vorpal.plateforme.api.subscription_view import notice
from vorpal.plateforme.control.models import Appartenance, Entreprise, Utilisateur
from vorpal.plateforme.control.users import authenticate, change_password, normalize_email
from vorpal.plateforme.security import ratelimit, support
from vorpal.plateforme.security.lockout import TooManyAttemptsError
from vorpal.plateforme.security.login import login
from vorpal.plateforme.security.rbac import core_user
from vorpal.plateforme.security.sessions import (
    COOKIE_NAME,
    POSTE_HEADER,
    IssuedSession,
    clear_cookie_header,
    desktop_id,
    set_cookie_header,
)
from vorpal.plateforme.security.totp import requires_enrollment

router = APIRouter(prefix="/auth", tags=["Authentification"])

_SLUG = r"^[a-z][a-z0-9_]{0,55}$"
# Identifiant qui n'existe jamais : un slug inconnu est refusé comme un slug sans appartenance.
_NO_COMPANY = "00000000-0000-0000-0000-000000000000"

SESSION_ANY = require_session(allow_temporary_password=True)  # /me, mot de passe, déconnexion
SESSION_FULL = require_session()


# -- schémas ---------------------------------------------------------------------------------------
class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    entreprise: str | None = Field(default=None, pattern=_SLUG, description="Slug de l'entreprise.")
    totp_code: str | None = Field(default=None, max_length=32)
    device_id: str | None = Field(default=None, max_length=64)
    trust_device: bool = False


class CompanyChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entreprise: str = Field(pattern=_SLUG, description="Slug de l'entreprise.")


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str
    nom: str


class CompanyOut(BaseModel):
    id: str
    slug: str
    nom: str
    statut: str


class SessionOut(BaseModel):
    csrf_token: str
    expires_at: datetime
    must_change_password: bool
    must_enroll_2fa: bool
    utilisateur: UserOut
    entreprise: CompanyOut | None


class MeOut(BaseModel):
    utilisateur: UserOut
    entreprise: CompanyOut | None
    role: str | None
    permissions: list[str]
    entreprises: list[CompanyOut]
    csrf_token: str
    must_change_password: bool
    must_enroll_2fa: bool
    # C7 : avis d'abonnement de l'entreprise de la session (null sans entreprise). Champ ajouté.
    abonnement: SubscriptionNotice | None = None


# -- aides -----------------------------------------------------------------------------------------
def _client_address(request: Request) -> str | None:
    return request.client.host if request.client else None


def _company_out(row: Entreprise) -> CompanyOut:
    return CompanyOut(id=row.id, slug=row.slug, nom=row.nom, statut=row.statut)


def _resolve_company(db: Session, email: str, slug: str | None) -> str | None:
    """Entreprise demandée à la connexion (vérifiée ensuite par ``login`` : appartenance active)."""
    if slug is not None:
        return db.scalar(select(Entreprise.id).where(Entreprise.slug == slug)) or _NO_COMPANY
    try:
        mail = normalize_email(email)
    except ValidationError:
        return None
    ids = list(
        db.scalars(
            select(Appartenance.entreprise_id)
            .join(Utilisateur, Utilisateur.id == Appartenance.utilisateur_id)
            .where(
                Utilisateur.email == mail,
                Utilisateur.actif.is_(True),
                Appartenance.actif.is_(True),
            )
            .limit(2)
        )
    )
    return ids[0] if len(ids) == 1 else None  # plusieurs appartenances : le client choisit


def _set_cookie(response: Response, issued: IssuedSession) -> None:
    response.headers.append("Set-Cookie", set_cookie_header(issued.token, issued.max_age_seconds))


def _session_out(db: Session, issued: IssuedSession, *, must_change: bool, must_enroll: bool) -> SessionOut:
    user = db.get(Utilisateur, issued.info.utilisateur_id)
    if user is None:  # impossible : la session vient d'être émise pour cet utilisateur
        raise ApiError(500, "internal_error", "Une erreur interne est survenue.")
    company = (
        db.get(Entreprise, issued.info.entreprise_id) if issued.info.entreprise_id else None
    )
    return SessionOut(
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
        must_change_password=must_change,
        must_enroll_2fa=must_enroll,
        utilisateur=UserOut(id=user.id, email=user.email, nom=user.nom),
        entreprise=_company_out(company) if company is not None else None,
    )


# -- routes ------------------------------------------------------------------------------------------
@router.post(
    "/login",
    summary="Connexion",
    description=(
        "Ouvre une session (cookie HttpOnly). La réponse donne le jeton CSRF à renvoyer dans "
        "`X-CSRF-Token`. Codes : `invalid_credentials`, `totp_required`, `totp_invalid`, "
        "`too_many_attempts` (en-tête `Retry-After`), `company_forbidden`, `device_revoked`."
    ),
)
def login_route(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> SessionOut:
    entreprise_id = _resolve_company(db, body.email, body.entreprise)
    try:
        result = login(
            db,
            email=body.email,
            password=body.password,
            hasher=services.hasher,
            sessions=services.sessions,
            adresse=_client_address(request),
            user_agent=request.headers.get("user-agent"),
            entreprise_id=entreprise_id,
            device_id=body.device_id,
            trust_device=body.trust_device,
            previous_token=request.cookies.get(COOKIE_NAME),
            totp=services.totp,
            totp_code=body.totp_code,
            policy=services.login_policy,
            poste_id=desktop_id(request.headers.get(POSTE_HEADER)),
        )
    except ValidationError as exc:
        if exc.code in ("company_forbidden", "device_revoked"):
            raise ApiError(403, exc.code, exc.message) from exc
        raise
    out = _session_out(
        db,
        result.session,
        must_change=result.must_change_password,
        must_enroll=result.must_enroll_2fa,
    )
    _set_cookie(response, result.session)
    return out


@router.post("/logout", status_code=204, summary="Déconnexion")
def logout_route(
    principal: Annotated[Principal, Depends(SESSION_ANY)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> Response:
    services.sessions.revoke(db, principal.token)
    db.commit()
    return Response(status_code=204, headers={"Set-Cookie": clear_cookie_header()})


@router.get("/me", summary="Utilisateur, entreprise et permissions de la session")
def me_route(
    principal: Annotated[Principal, Depends(SESSION_ANY)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> MeOut:
    companies = list(db.scalars(
        select(Entreprise)
        .join(Appartenance, Appartenance.entreprise_id == Entreprise.id)
        .where(Appartenance.utilisateur_id == principal.utilisateur_id, Appartenance.actif.is_(True))
        .order_by(Entreprise.slug)
    ).all())
    if principal.operateur_vorpal:
        companies = []  # un opérateur n'est membre d'aucune entreprise (C5)
    current: Entreprise | None = None
    role: str | None = None
    permissions: list[str] = []
    entreprise_id = principal.entreprise_id
    if entreprise_id is not None and principal.operateur_vorpal:
        # C5 : sans octroi en cours, l'opérateur ne voit ni l'entreprise ni ses droits.
        try:
            grant = support.resolve_access(
                db, principal.utilisateur_id, entreprise_id, services.sessions.clock()
            )
        except support.SupportDeniedError:
            companies = []
        else:
            current = db.get(Entreprise, entreprise_id)
            companies = [current] if current is not None else []
            role = support.SUPPORT_ROLE
            permissions = sorted(
                support.support_permissions(services.known, write=grant.write)
            )
    elif entreprise_id is not None:
        user = core_user(db, principal.utilisateur_id, entreprise_id, services.known)
        if user.is_active:  # appartenance toujours active
            current = next((c for c in companies if c.id == entreprise_id), None)
            role = user.roles[0].name if user.roles else None
            permissions = sorted(user.effective_permissions())
    must_enroll = (
        current is not None and requires_enrollment(db, principal.utilisateur_id, current.id)
    )
    return MeOut(
        utilisateur=UserOut(id=principal.utilisateur_id, email=principal.email, nom=principal.nom),
        entreprise=_company_out(current) if current is not None else None,
        role=role,
        permissions=permissions,
        entreprises=[_company_out(c) for c in companies],
        csrf_token=principal.csrf_token,
        must_change_password=principal.must_change_password,
        must_enroll_2fa=must_enroll,
        abonnement=(
            SubscriptionNotice(**notice(services.subscription_gate.effective(db, current.id)))
            if current is not None
            else None
        ),
    )


@router.post(
    "/company",
    summary="Changer d'entreprise",
    description="Parmi les entreprises de l'utilisateur. La session est remplacée (rotation).",
)
def company_route(
    body: CompanyChoice,
    request: Request,
    response: Response,
    principal: Annotated[Principal, Depends(SESSION_FULL)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> SessionOut:
    entreprise_id = db.scalar(select(Entreprise.id).where(Entreprise.slug == body.entreprise))
    try:
        issued = services.sessions.rotate(
            db,
            principal.token,
            entreprise_id=entreprise_id or _NO_COMPANY,
            adresse=_client_address(request),
            user_agent=request.headers.get("user-agent"),
        )
    except ValidationError as exc:
        db.rollback()
        code = "device_revoked" if exc.code == "device_revoked" else "company_forbidden"
        raise ApiError(403, code, exc.message) from exc
    except support.SupportDeniedError as exc:
        db.rollback()
        raise ApiError(403, exc.code, exc.message) from exc
    if issued is None:
        raise ApiError(
            401,
            "session_expired",
            "Session expirée ou invalide : reconnectez-vous.",
            headers={"Set-Cookie": clear_cookie_header()},
        )
    must_enroll = issued.info.entreprise_id is not None and requires_enrollment(
        db, principal.utilisateur_id, issued.info.entreprise_id
    )
    out = _session_out(db, issued, must_change=False, must_enroll=must_enroll)
    if principal.operateur_vorpal and issued.info.entreprise_id is not None:
        support.journal(
            db, principal.utilisateur_id, issued.info.entreprise_id, "support.session.open", {}
        )
    db.commit()
    _set_cookie(response, issued)
    return out


@router.post(
    "/password",
    status_code=204,
    summary="Changer son mot de passe",
    description=(
        "Seule action permise avec un mot de passe temporaire (avec `/me` et la déconnexion). "
        "Toutes les sessions de l'utilisateur sont révoquées : il faut se reconnecter."
    ),
)
def password_route(
    body: PasswordChange,
    principal: Annotated[Principal, Depends(SESSION_ANY)],
    db: Annotated[Session, Depends(control_db)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> Response:
    now = services.sessions.clock()
    decision = ratelimit.consume(
        db, f"password:{principal.utilisateur_id}", services.password_bucket, now=now
    )
    db.commit()  # le jeton consommé ne doit pas être perdu si la suite échoue
    if not decision.allowed:
        raise TooManyAttemptsError(decision.retry_after)
    authenticate(db, principal.email, body.current_password, hasher=services.hasher)
    change_password(
        db, principal.utilisateur_id, body.new_password, hasher=services.hasher, now=now
    )
    db.commit()
    return Response(status_code=204, headers={"Set-Cookie": clear_cookie_header()})
