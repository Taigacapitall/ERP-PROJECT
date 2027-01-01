"""Sessions côté serveur (B4, cahier v1.1 §5.2), appareils de confiance et cookie ``__Host-``.

Identifiant de 256 bits (``secrets.token_urlsafe(32)``), stocké haché (SHA-256 : inutile d'étirer
un jeton à forte entropie). Inactivité 30 minutes, durée absolue 12 heures ; session d'appareil de
confiance : 30 jours. Révocation immédiate : chaque validation relit la ligne, l'utilisateur,
l'appareil et le réglage de l'entreprise. La dernière activité n'est réécrite que si l'écart
dépasse ``touch_interval`` (pas d'écriture à chaque requête). Horloge injectée.
L'envoi réel du cookie se fera en D1/D2 : ici, des fonctions pures construisent ses attributs.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Appareil, Appartenance, Entreprise, Utilisateur
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.security import support
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now
from vorpal.plateforme.security.csrf import csrf_token_for

COOKIE_NAME = "__Host-vorpal_session"
_DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
# Poste de bureau (J6) : en-tête posé par la coque, hors de portée de la page.
POSTE_HEADER = "X-Vorpal-Poste"
DESKTOP_PREFIX = "bureau-"
_POSTE = re.compile(r"bureau-[0-9a-f]{32}")


def desktop_id(raw: str | None) -> str | None:
    """Identifiant de poste bien formé, sinon ``None``."""
    return raw if raw is not None and _POSTE.fullmatch(raw) else None


def poste_revoked(db: Session, poste_id: str, *, user_id: str, entreprise_id: str | None) -> bool:
    """Poste révoqué pour l'entreprise (ADR-059, règle 12) ; sans entreprise : pour ce compte."""
    query = select(Appareil.id).where(
        Appareil.device_id == poste_id, Appareil.revoque_le.is_not(None)
    )
    if entreprise_id is None:
        query = query.where(Appareil.utilisateur_id == user_id)
    else:
        query = query.join(
            Appartenance, Appartenance.utilisateur_id == Appareil.utilisateur_id
        ).where(Appartenance.entreprise_id == entreprise_id)
    return db.scalar(query.limit(1)) is not None


def device_revoked_error() -> ValidationError:
    return ValidationError(
        "Ce poste a été révoqué par un administrateur.", code="device_revoked"
    )


@dataclass(frozen=True)
class SessionPolicy:
    idle: timedelta = timedelta(minutes=30)
    absolute: timedelta = timedelta(hours=12)
    trusted: timedelta = timedelta(days=30)
    touch_interval: timedelta = timedelta(minutes=1)


@dataclass(frozen=True)
class SessionInfo:
    session_id: str
    utilisateur_id: str
    entreprise_id: str | None
    appareil_id: str | None
    poste_id: str | None = None


@dataclass(frozen=True)
class IssuedSession:
    token: str  # secret : à placer uniquement dans le cookie
    csrf_token: str
    info: SessionInfo
    expires_at: datetime
    max_age_seconds: int
    trusted: bool


class _Unset:
    pass


UNSET = _Unset()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def cookie_attributes(max_age_seconds: int | None = None) -> dict[str, Any]:
    """Attributs du cookie de session : Secure, HttpOnly, SameSite=Lax, Path=/, sans Domain."""
    return {
        "key": COOKIE_NAME,
        "secure": True,
        "httponly": True,
        "samesite": "lax",
        "path": "/",
        "max_age": max_age_seconds,
    }


def set_cookie_header(token: str, max_age_seconds: int) -> str:
    return f"{COOKIE_NAME}={token}; Max-Age={max_age_seconds}; Path=/; Secure; HttpOnly; SameSite=Lax"


def clear_cookie_header() -> str:
    return f"{COOKIE_NAME}=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Lax"


def _rowcount(result: Any) -> int:
    return int(cast("CursorResult[Any]", result).rowcount)


def require_membership(db: Session, user_id: str, entreprise_id: str) -> None:
    found = db.scalar(
        select(Appartenance.id).where(
            Appartenance.utilisateur_id == user_id,
            Appartenance.entreprise_id == entreprise_id,
            Appartenance.actif.is_(True),
        )
    )
    if found is None:
        raise ValidationError("Accès à cette entreprise refusé.", code="company_forbidden")


class SessionService:
    def __init__(self, clock: Clock = utc_now, policy: SessionPolicy | None = None) -> None:
        self.clock = clock
        self.policy = policy or SessionPolicy()

    def issue(
        self,
        db: Session,
        *,
        user_id: str,
        entreprise_id: str | None = None,
        appareil_id: str | None = None,
        adresse: str | None = None,
        user_agent: str | None = None,
        poste_id: str | None = None,
    ) -> IssuedSession:
        """Crée toujours une session neuve (jamais d'identifiant fourni par le client)."""
        now = self.clock()
        token = secrets.token_urlsafe(32)
        trusted = appareil_id is not None
        lifetime = self.policy.trusted if trusted else self.policy.absolute
        row = SessionModel(
            id=hash_token(token),
            utilisateur_id=user_id,
            entreprise_id=entreprise_id,
            appareil_id=appareil_id,
            poste_id=poste_id,
            cree_le=now,
            derniere_activite_le=now,
            expire_le=now + lifetime,
            adresse_ip=adresse[:45] if adresse else None,
            user_agent=user_agent[:255] if user_agent else None,
        )
        db.add(row)
        db.flush()
        return IssuedSession(
            token=token,
            csrf_token=csrf_token_for(token),
            info=SessionInfo(row.id, user_id, entreprise_id, appareil_id, poste_id),
            expires_at=now + lifetime,
            max_age_seconds=int(lifetime.total_seconds()),
            trusted=trusted,
        )

    def validate(self, db: Session, token: str | None) -> SessionInfo | None:
        if not token or len(token) > 200:
            return None
        row = db.get(SessionModel, hash_token(token), populate_existing=True)
        if row is None or row.revoque_le is not None:
            return None
        now = self.clock()
        if now >= as_utc(row.expire_le):
            return None
        trusted = row.appareil_id is not None
        last = as_utc(row.derniere_activite_le)
        if now - last >= (self.policy.trusted if trusted else self.policy.idle):
            return None
        user = db.get(Utilisateur, row.utilisateur_id, populate_existing=True)
        if user is None or not user.actif:
            row.revoque_le = now
            db.flush()
            return None
        if trusted and not self._trust_still_valid(db, row):
            return None
        if now - last >= self.policy.touch_interval:
            row.derniere_activite_le = now
            db.flush()
        return SessionInfo(
            row.id, row.utilisateur_id, row.entreprise_id, row.appareil_id, row.poste_id
        )

    @staticmethod
    def _trust_still_valid(db: Session, row: SessionModel) -> bool:
        device = db.get(Appareil, row.appareil_id, populate_existing=True) if row.appareil_id else None
        if device is None or not device.de_confiance or device.revoque_le is not None:
            return False
        if row.entreprise_id is None:
            return False
        company = db.get(Entreprise, row.entreprise_id, populate_existing=True)
        return company is not None and company.appareils_confiance_autorises

    def revoke(self, db: Session, token: str | None) -> bool:
        if not token:
            return False
        result = db.execute(
            update(SessionModel)
            .where(SessionModel.id == hash_token(token), SessionModel.revoque_le.is_(None))
            .values(revoque_le=self.clock())
        )
        return _rowcount(result) == 1

    def rotate(
        self,
        db: Session,
        token: str | None,
        *,
        entreprise_id: str | _Unset | None = UNSET,
        adresse: str | None = None,
        user_agent: str | None = None,
    ) -> IssuedSession | None:
        """Rotation (changement de privilège) : l'ancienne session est révoquée, une neuve émise.

        Changer d'entreprise exige une appartenance active (opérateur Vorpal : un octroi de support en
        cours, C5) et retire le statut d'appareil de confiance.
        """
        info = self.validate(db, token)
        if info is None or token is None:
            return None
        company = info.entreprise_id if isinstance(entreprise_id, _Unset) else entreprise_id
        device = info.appareil_id
        if company != info.entreprise_id:
            if company is not None:
                if support.is_operator(db, info.utilisateur_id):
                    support.resolve_access(db, info.utilisateur_id, company, self.clock())
                else:
                    require_membership(db, info.utilisateur_id, company)
            device = None
            if info.poste_id and company is not None and poste_revoked(
                db, info.poste_id, user_id=info.utilisateur_id, entreprise_id=company
            ):
                raise device_revoked_error()
        self.revoke(db, token)
        return self.issue(
            db,
            user_id=info.utilisateur_id,
            entreprise_id=company,
            appareil_id=device,
            poste_id=info.poste_id,
            adresse=adresse,
            user_agent=user_agent,
        )


# -- appareils de confiance ----------------------------------------------------------------------
def register_device(
    db: Session, user_id: str, device_id: str, *, now: datetime, libelle: str | None = None
) -> Appareil:
    """Enregistre (ou ré-active, après une nouvelle saisie du mot de passe) un appareil de confiance."""
    # Un identifiant de poste de bureau ne passe jamais par ce chemin : il lèverait sa révocation.
    if not _DEVICE_ID.fullmatch(device_id) or device_id.startswith(DESKTOP_PREFIX):
        raise ValidationError("Identifiant d'appareil invalide.", code="invalid_device_id")
    device = db.scalar(
        select(Appareil).where(Appareil.utilisateur_id == user_id, Appareil.device_id == device_id)
    )
    if device is None:
        device = Appareil(utilisateur_id=user_id, device_id=device_id, libelle=libelle)
        db.add(device)
    device.de_confiance = True
    device.revoque_le = None
    device.dernier_vu_le = now
    db.flush()
    return device


def revoke_device(db: Session, user_id: str, device_id: str, *, now: datetime) -> bool:
    """Révoque l'appareil et toutes ses sessions, immédiatement."""
    device = db.scalar(
        select(Appareil).where(Appareil.utilisateur_id == user_id, Appareil.device_id == device_id)
    )
    if device is None:
        return False
    device.de_confiance = False
    device.revoque_le = now
    db.execute(
        update(SessionModel)
        .where(SessionModel.appareil_id == device.id, SessionModel.revoque_le.is_(None))
        .values(revoque_le=now)
    )
    close_poste_sessions(db, device_id, [user_id], now=now)
    db.flush()
    return True


def set_company_trusted_devices(db: Session, entreprise_id: str, allowed: bool, *, now: datetime) -> None:
    """Réglage d'entreprise ; l'interdire révoque aussitôt les sessions d'appareil de confiance."""
    company = db.get(Entreprise, entreprise_id)
    if company is None:
        raise ValidationError("Entreprise introuvable.", code="company_not_found")
    company.appareils_confiance_autorises = allowed
    company.modifie_le = now
    if not allowed:
        db.execute(
            update(SessionModel)
            .where(
                SessionModel.entreprise_id == entreprise_id,
                SessionModel.appareil_id.is_not(None),
                SessionModel.revoque_le.is_(None),
            )
            .values(revoque_le=now)
        )
    db.flush()


def revoke_company_sessions(db: Session, entreprise_id: str, *, now: datetime) -> int:
    """Révoque TOUTES les sessions vivantes de l'entreprise (C7 : suspension ou résiliation).

    Le critère est la colonne ``entreprise_id`` de la session (posée par le serveur à la connexion, R5) :
    un utilisateur membre de deux entreprises garde sa session de l'autre entreprise. Ne valide pas la
    transaction (``flush`` seulement) ; renvoie le nombre de sessions révoquées.
    """
    result = db.execute(
        update(SessionModel)
        .where(SessionModel.entreprise_id == entreprise_id, SessionModel.revoque_le.is_(None))
        .values(revoque_le=now)
    )
    db.flush()
    return _rowcount(result)


def close_poste_sessions(
    db: Session,
    poste_id: str,
    user_ids: list[str],
    *,
    now: datetime,
    entreprise_id: str | None = None,
) -> int:
    """Ferme les sessions vivantes d'un poste ; avec une entreprise, celles des autres restent."""
    query = update(SessionModel).where(
        SessionModel.poste_id == poste_id,
        SessionModel.utilisateur_id.in_(user_ids),
        SessionModel.revoque_le.is_(None),
    )
    if entreprise_id is not None:
        query = query.where(
            or_(SessionModel.entreprise_id == entreprise_id, SessionModel.entreprise_id.is_(None))
        )
    result = db.execute(query.values(revoque_le=now))
    db.flush()
    return _rowcount(result)
