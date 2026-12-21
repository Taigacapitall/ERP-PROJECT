"""Contrôle serveur de l'abonnement à chaque requête d'entreprise (brique C7, cahier §8.1).

``SubscriptionGate`` lit l'abonnement de l'entreprise DE LA SESSION (R5) dans la base de contrôle, avec un
cache par entreprise de 30 s (comme la revérification du statut par ``TenantRuntime``) : au plus une
lecture par entreprise et par 30 s et par processus. Le statut EFFECTIF est recalculé à chaque requête
depuis l'état en cache et le jour courant : le passage de minuit n'attend pas l'expiration du cache.

- ``suspendu`` / ``resilie`` effectifs : 403 ``company_suspended`` (même code que le statut d'entreprise) ;
- ``grace`` effectif : toute méthode non sûre (autre que GET, HEAD, OPTIONS) est refusée en 403
  ``subscription_read_only``. Le critère est la MÉTHODE, appliquée par la garde que toute route d'entreprise
  traverse : aucune liste de routes, donc les routes futures sont couvertes d'office ;
- une lecture impossible lève l'erreur d'origine : l'entreprise n'est jamais laissée ouverte par erreur.

Les changements faits par le même processus invalident le cache (``invalidate``) ; ceux d'un autre processus
(script d'exploitation) prennent effet au plus tard après ``ttl``.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.control.models import Abonnement
from vorpal.plateforme.security.clock import Clock, utc_now
from vorpal.plateforme.security.csrf import requires_csrf
from vorpal.plateforme.tenancy.subscription import (
    IMPLICIT_STATE,
    Effective,
    SubscriptionState,
    effective_status,
    reference_day,
)

_MAX_ENTRIES = 1024


class SubscriptionGate:
    def __init__(self, *, clock: Clock = utc_now, ttl: timedelta = timedelta(seconds=30)) -> None:
        self._clock = clock
        self._ttl = ttl
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[datetime, SubscriptionState | None]] = {}

    def state(self, db: Session, entreprise_id: str) -> SubscriptionState | None:
        """État enregistré (``None`` : aucune ligne), relu au plus toutes les ``ttl``."""
        now = self._clock()
        with self._lock:
            hit = self._cache.get(entreprise_id)
        if hit is not None and now - hit[0] < self._ttl:
            return hit[1]
        row = db.execute(
            select(Abonnement.statut, Abonnement.echeance_le, Abonnement.delai_grace_jours).where(
                Abonnement.entreprise_id == entreprise_id
            )
        ).one_or_none()
        value = None if row is None else SubscriptionState(row.statut, row.echeance_le, row.delai_grace_jours)
        with self._lock:
            if len(self._cache) >= _MAX_ENTRIES:
                self._cache.clear()
            self._cache[entreprise_id] = (now, value)
        return value

    def tracked(self, db: Session, entreprise_id: str) -> bool:
        return self.state(db, entreprise_id) is not None

    def effective(self, db: Session, entreprise_id: str) -> Effective:
        state = self.state(db, entreprise_id) or IMPLICIT_STATE
        return effective_status(state, reference_day(self._clock()))

    def invalidate(self, entreprise_id: str) -> None:
        with self._lock:
            self._cache.pop(entreprise_id, None)

    def enforce(self, db: Session, entreprise_id: str, method: str) -> Effective:
        """Refuse la requête si l'abonnement l'exige ; renvoie le statut effectif sinon."""
        effective = self.effective(db, entreprise_id)
        if not effective.allows_access:
            raise ApiError(
                403, "company_suspended", "Entreprise suspendue : abonnement à régulariser."
            )
        if effective.read_only and requires_csrf(method):
            raise ApiError(
                403,
                "subscription_read_only",
                "Abonnement échu : l'entreprise est en lecture seule. Régularisez l'abonnement.",
            )
        return effective
