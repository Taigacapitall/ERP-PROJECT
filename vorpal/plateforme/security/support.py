"""Accès de support de Vorpal (brique C5, cahier §5.4). Indépendant de tout framework web.

Un OPÉRATEUR (``utilisateurs.operateur_vorpal``, posé par ``scripts/c5_support.py`` seulement) n'agit dans
une entreprise que si, à l'instant de la requête : son compte est actif, son second facteur est actif,
l'entreprise autorise le support, et un octroi à son nom est en cours. Tout est relu à chaque appel, sans
cache : expiration, révocation et coupure prennent effet à la requête suivante. Au moindre doute, refus.

Les fonctions d'écriture ne valident pas la transaction (``flush`` au plus) : l'appelant le fait.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.core.security import Role as CoreRole
from vorpal.core.security import User
from vorpal.plateforme.control.models import (
    Entreprise,
    JournalControle,
    OctroiSupport,
    Utilisateur,
)
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.totp import has_active_factor

INITIAL_DURATION = timedelta(days=7)
MAX_DURATION = timedelta(hours=72)
SUPPORT_ROLE = "support"
ACTOR_PREFIX = "support:"
INITIAL_REASON = "Installation et import des données (ouverture de l'entreprise)."
# Même avec un octroi d'écriture, le support ne gère ni les comptes, ni ses accès, ni l'abonnement.
FORBIDDEN_PERMISSIONS = frozenset(
    {"plateforme.users", "plateforme.support", "plateforme.subscription"}
)


class SupportDeniedError(VorpalError):
    """Refus d'accès de support (``support_access_denied`` ou ``support_disabled``)."""


def _denied() -> SupportDeniedError:
    return SupportDeniedError("Accès de support refusé.", code="support_access_denied")


def disabled_error() -> SupportDeniedError:
    return SupportDeniedError(
        "L'accès de support est désactivé par l'entreprise.", code="support_disabled"
    )


@dataclass(frozen=True)
class SupportAccess:
    """Accès en cours : ``grant_id`` sert de référence dans l'audit."""

    grant_id: str
    write: bool


def is_operator(db: Session, user_id: str) -> bool:
    return (
        db.scalar(select(Utilisateur.operateur_vorpal).where(Utilisateur.id == user_id)) is True
    )


def _usable(grant: OctroiSupport, now: datetime) -> bool:
    start, end = as_utc(grant.debut_le), as_utc(grant.fin_le)
    if grant.revoque_le is not None or not start <= now < end:
        return False
    # Durée hors limites (ligne forgée ou abîmée) : l'octroi ne vaut rien.
    limit = MAX_DURATION if grant.ecriture else INITIAL_DURATION
    return end - start <= limit


def resolve_access(db: Session, user_id: str, entreprise_id: str, now: datetime) -> SupportAccess:
    """Accès de l'opérateur à l'entreprise à l'instant ``now``, ou ``SupportDeniedError``."""
    user = db.execute(
        select(Utilisateur.actif, Utilisateur.operateur_vorpal).where(Utilisateur.id == user_id)
    ).one_or_none()
    if user is None or user.actif is not True or user.operateur_vorpal is not True:
        raise _denied()
    if not has_active_factor(db, user_id):
        raise _denied()
    allowed = db.execute(
        select(Entreprise.support_autorise).where(Entreprise.id == entreprise_id)
    ).one_or_none()
    if allowed is None:
        raise _denied()
    if allowed.support_autorise is not True:
        raise disabled_error()
    grants = db.scalars(
        select(OctroiSupport)
        .where(
            OctroiSupport.entreprise_id == entreprise_id,
            OctroiSupport.beneficiaire_id == user_id,
            OctroiSupport.revoque_le.is_(None),
        )
        .order_by(OctroiSupport.fin_le.desc(), OctroiSupport.id)
        .execution_options(populate_existing=True)
    ).all()
    usable = [g for g in grants if _usable(g, now)]
    if not usable:
        raise _denied()
    writing = next((g for g in usable if g.ecriture is True), None)
    return SupportAccess(grant_id=(writing or usable[0]).id, write=writing is not None)


def support_permissions(known: frozenset[str], *, write: bool) -> frozenset[str]:
    if not write:
        return frozenset(p for p in known if p.endswith(".view"))
    return known - FORBIDDEN_PERMISSIONS


def support_user(user_id: str, email: str, known: frozenset[str], *, write: bool) -> User:
    """``User`` du Core : son nom ``support:<courriel>`` marque les entrées d'audit des modules."""
    permissions = support_permissions(known, write=write)
    return User(
        id=user_id,
        username=f"{ACTOR_PREFIX}{email}",
        roles=(CoreRole(name=SUPPORT_ROLE, permissions=permissions),),
    )


# -- gestion des octrois ------------------------------------------------------------------------------
def journal(
    db: Session,
    actor_id: str | None,
    entreprise_id: str,
    action: str,
    details: dict[str, object],
) -> None:
    db.add(
        JournalControle(
            acteur_id=actor_id, entreprise_id=entreprise_id, action=action, details=details
        )
    )


def find_operator(db: Session, email: str) -> Utilisateur | None:
    """Opérateur actif portant ce courriel (le second facteur est contrôlé à l'accès)."""
    return db.scalar(
        select(Utilisateur).where(
            Utilisateur.email == email.strip().lower(),
            Utilisateur.operateur_vorpal.is_(True),
            Utilisateur.actif.is_(True),
        )
    )


def list_operators(db: Session) -> list[Utilisateur]:
    return list(
        db.scalars(
            select(Utilisateur)
            .where(Utilisateur.operateur_vorpal.is_(True), Utilisateur.actif.is_(True))
            .order_by(Utilisateur.email)
        )
    )


def create_grant(
    db: Session,
    *,
    entreprise_id: str,
    granted_by: str,
    operator_id: str,
    reason: str,
    duration: timedelta,
    write: bool,
    now: datetime,
    request_id: str = "",
) -> OctroiSupport:
    """Octroi d'une intervention : 72 h au plus (l'appelant vérifie l'interrupteur)."""
    if not timedelta(0) < duration <= MAX_DURATION:
        raise SupportDeniedError("Durée d'octroi hors limites (72 h au plus).", code="grant_too_long")
    grant = OctroiSupport(
        entreprise_id=entreprise_id,
        accorde_par=granted_by,
        beneficiaire_id=operator_id,
        motif=reason,
        debut_le=now,
        fin_le=now + duration,
        ecriture=write,
    )
    db.add(grant)
    db.flush()
    journal(
        db, granted_by, entreprise_id, "support.grant",
        {"octroi": grant.id, "beneficiaire": operator_id, "ecriture": write,
         "duree_secondes": int(duration.total_seconds()), "request_id": request_id},
    )
    return grant


def grant_initial(
    db: Session, *, entreprise_id: str, owner_id: str, operator_email: str, now: datetime
) -> OctroiSupport | None:
    """Octroi d'ouverture : 7 jours, lecture seule. Rien si l'entreprise a déjà eu un octroi (reprise),
    si le support est coupé ou si l'opérateur désigné n'existe pas (échec fermé)."""
    operator = find_operator(db, operator_email)
    company = db.get(Entreprise, entreprise_id)
    if operator is None or company is None or company.support_autorise is not True:
        return None
    existing = db.scalar(
        select(OctroiSupport.id).where(OctroiSupport.entreprise_id == entreprise_id).limit(1)
    )
    if existing is not None:
        return None
    grant = OctroiSupport(
        entreprise_id=entreprise_id,
        accorde_par=owner_id,
        beneficiaire_id=operator.id,
        motif=INITIAL_REASON,
        debut_le=now,
        fin_le=now + INITIAL_DURATION,
        ecriture=False,
    )
    db.add(grant)
    db.flush()
    journal(
        db, owner_id, entreprise_id, "support.grant.initial",
        {"octroi": grant.id, "beneficiaire": operator.id, "ecriture": False},
    )
    return grant


def revoke_grants(
    db: Session, *, now: datetime, entreprise_id: str | None = None, operator_id: str | None = None
) -> int:
    """Révoque tous les octrois non échus d'une entreprise ou d'un opérateur."""
    if entreprise_id is None and operator_id is None:
        raise ValueError("Préciser une entreprise ou un opérateur.")
    conditions: list[ColumnElement[bool]] = [OctroiSupport.revoque_le.is_(None)]
    if entreprise_id is not None:
        conditions.append(OctroiSupport.entreprise_id == entreprise_id)
    if operator_id is not None:
        conditions.append(OctroiSupport.beneficiaire_id == operator_id)
    ids = [
        g.id
        for g in db.scalars(select(OctroiSupport).where(*conditions))
        if as_utc(g.fin_le) > now
    ]
    if ids:
        db.execute(update(OctroiSupport).where(OctroiSupport.id.in_(ids)).values(revoque_le=now))
    return len(ids)
