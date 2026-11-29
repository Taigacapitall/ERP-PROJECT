"""Utilisateurs (brique B3) : création, authentification, mots de passe, activation.

Logique indépendante de tout framework web. Les fonctions s'appuient sur une ``Session``
SQLAlchemy fournie par l'appelant, font un ``flush`` et ne valident jamais la transaction
(``commit`` à la charge de l'appelant). En cas de ``DuplicateEmailError`` après un conflit
concurrent, l'appelant doit annuler (``rollback``) sa transaction.

Réinitialiser, changer le mot de passe ou désactiver un utilisateur révoque toutes ses sessions.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError, VorpalError
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.models import Utilisateur
from vorpal.plateforme.security.passwords import AuthenticationError, PasswordService

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class UserNotFoundError(VorpalError):
    def __init__(self) -> None:
        super().__init__("Utilisateur introuvable.", code="user_not_found")


class DuplicateEmailError(ValidationError):
    def __init__(self) -> None:
        super().__init__("Cette adresse e-mail est déjà utilisée.", code="email_taken")


def normalize_email(email: str) -> str:
    """Minuscules, sans espaces ; ASCII seulement (contrainte ``email = lower(email)`` de B1)."""
    value = unicodedata.normalize("NFKC", email).strip().lower()
    if len(value) > 254 or not value.isascii() or not _EMAIL.fullmatch(value):
        raise ValidationError("Adresse e-mail invalide.", code="invalid_email")
    return value


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _get(session: Session, user_id: str) -> Utilisateur:
    user = session.get(Utilisateur, user_id)
    if user is None:
        raise UserNotFoundError()
    return user


def _revoke_sessions(session: Session, user_id: str, now: datetime) -> None:
    session.execute(
        update(SessionModel)
        .where(SessionModel.utilisateur_id == user_id, SessionModel.revoque_le.is_(None))
        .values(revoque_le=now)
    )


def _create(
    session: Session, email: str, nom: str, password: str, temporary: bool, hasher: PasswordService
) -> Utilisateur:
    mail = normalize_email(email)
    nom = nom.strip()
    if not nom:
        raise ValidationError("Le nom est obligatoire.", code="invalid_name")
    if session.scalar(select(Utilisateur.id).where(Utilisateur.email == mail)) is not None:
        raise DuplicateEmailError()
    user = Utilisateur(
        email=mail,
        nom=nom,
        mot_de_passe_hash=hasher.hash(password, email=mail),
        mot_de_passe_temporaire=temporary,
        actif=True,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        raise DuplicateEmailError() from exc
    return user


def create_user(
    session: Session, *, email: str, nom: str, password: str, hasher: PasswordService
) -> Utilisateur:
    return _create(session, email, nom, password, False, hasher)


def create_user_with_temporary_password(
    session: Session, *, email: str, nom: str, hasher: PasswordService
) -> tuple[Utilisateur, str]:
    """Crée un utilisateur avec un mot de passe temporaire (à changer à la première connexion)."""
    temporary = hasher.generate_temporary()
    return _create(session, email, nom, temporary, True, hasher), temporary


def reset_password(
    session: Session, user_id: str, *, hasher: PasswordService, now: datetime | None = None
) -> str:
    """Réinitialisation par l'administrateur : retourne le mot de passe temporaire (une seule fois)."""
    stamp = _now(now)
    user = _get(session, user_id)
    temporary = hasher.generate_temporary()
    user.mot_de_passe_hash = hasher.hash(temporary)
    user.mot_de_passe_temporaire = True
    user.modifie_le = stamp
    _revoke_sessions(session, user.id, stamp)
    session.flush()
    return temporary


def change_password(
    session: Session,
    user_id: str,
    new_password: str,
    *,
    hasher: PasswordService,
    now: datetime | None = None,
) -> None:
    """Définit un nouveau mot de passe (lève ``PasswordPolicyError`` s'il est refusé)."""
    stamp = _now(now)
    user = _get(session, user_id)
    user.mot_de_passe_hash = hasher.hash(new_password, email=user.email)
    user.mot_de_passe_temporaire = False
    user.modifie_le = stamp
    _revoke_sessions(session, user.id, stamp)
    session.flush()


def deactivate_user(
    session: Session, user_id: str, *, now: datetime | None = None
) -> Utilisateur:
    stamp = _now(now)
    user = _get(session, user_id)
    user.actif = False
    user.modifie_le = stamp
    _revoke_sessions(session, user.id, stamp)
    session.flush()
    return user


def reactivate_user(
    session: Session, user_id: str, *, now: datetime | None = None
) -> Utilisateur:
    user = _get(session, user_id)
    user.actif = True
    user.modifie_le = _now(now)
    session.flush()
    return user


def authenticate(
    session: Session, email: str, password: str, *, hasher: PasswordService
) -> Utilisateur:
    """Vérifie les identifiants ; ``AuthenticationError`` identique pour tout échec.

    Compte inconnu, désactivé, sans mot de passe ou mauvais mot de passe : un calcul Argon2id
    est toujours effectué (temps de vérification constant). Re-hache si les paramètres ont changé.
    Si ``mot_de_passe_temporaire`` est vrai, l'appelant doit imposer le changement de mot de passe.
    """
    try:
        mail: str | None = normalize_email(email)
    except ValidationError:
        mail = None
    user = session.scalar(select(Utilisateur).where(Utilisateur.email == mail)) if mail else None
    stored = user.mot_de_passe_hash if user is not None and user.actif else None
    if user is None or stored is None:
        hasher.dummy_verify(password)
        raise AuthenticationError()
    if not hasher.verify(stored, password):
        raise AuthenticationError()
    if hasher.needs_rehash(stored):
        user.mot_de_passe_hash = hasher.hash_unchecked(password)
        session.flush()
    return user
