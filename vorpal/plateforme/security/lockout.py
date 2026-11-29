"""Force brute (B4) : blocage progressif par compte et, séparément, par adresse.

L'état se déduit de ``tentatives_connexion`` (historique des connexions) : échecs consécutifs
depuis le dernier succès, pour un identifiant d'une part, pour une adresse d'autre part. Après
chaque série de 5 échecs : blocage de 1, 5, 15 puis 60 minutes. Un succès remet à zéro le compteur
du compte et celui de l'adresse concernés. Un identifiant inconnu est bloqué comme un compte réel
(réponses uniformes). Pendant un blocage, les tentatives sont refusées sans être enregistrées
(elles ne prolongent pas le blocage). Un blocage par adresse ne touche jamais les comptes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.control.models import TentativeConnexion as T
from vorpal.plateforme.security.clock import as_utc


class TooManyAttemptsError(VorpalError):
    """Trop de tentatives (blocage ou limitation de débit) ; ne révèle rien sur le compte."""

    def __init__(self, retry_after: timedelta | None = None) -> None:
        super().__init__("Trop de tentatives. Réessayez plus tard.", code="too_many_attempts")
        self.retry_after_seconds = (
            max(1, math.ceil(retry_after.total_seconds())) if retry_after is not None else None
        )


@dataclass(frozen=True)
class LockoutPolicy:
    threshold: int = 5
    durations: tuple[timedelta, ...] = (
        timedelta(minutes=1),
        timedelta(minutes=5),
        timedelta(minutes=15),
        timedelta(minutes=60),
    )


@dataclass(frozen=True)
class LockStatus:
    blocked: bool
    retry_after: timedelta | None = None


def normalize_identifier(raw: str) -> str:
    return raw.strip().lower()[:254]


def _remaining(
    db: Session, column: Any, value: str, now: datetime, policy: LockoutPolicy
) -> timedelta | None:
    last_success = (
        select(func.coalesce(func.max(T.id), 0)).where(column == value, T.reussie.is_(True)).scalar_subquery()
    )
    count, last_failure = db.execute(
        select(func.count(T.id), func.max(T.cree_le)).where(
            column == value, T.reussie.is_(False), T.id > last_success
        )
    ).one()
    if not count or count % policy.threshold != 0 or last_failure is None:
        return None
    tier = min(count // policy.threshold - 1, len(policy.durations) - 1)
    left = as_utc(last_failure) + policy.durations[tier] - now
    return left if left > timedelta(0) else None


def check(
    db: Session,
    *,
    identifiant: str,
    adresse: str | None,
    now: datetime,
    policy: LockoutPolicy | None = None,
) -> LockStatus:
    pol = policy or LockoutPolicy()
    waits = [_remaining(db, T.identifiant, identifiant, now, pol)]
    if adresse is not None:
        waits.append(_remaining(db, T.adresse_ip, adresse, now, pol))
    active = [w for w in waits if w is not None]
    return LockStatus(True, max(active)) if active else LockStatus(False)


def record_attempt(
    db: Session, *, identifiant: str, adresse: str | None, success: bool, now: datetime
) -> None:
    db.add(
        T(identifiant=identifiant[:254], adresse_ip=adresse[:45] if adresse else None, reussie=success, cree_le=now)
    )
    db.flush()
