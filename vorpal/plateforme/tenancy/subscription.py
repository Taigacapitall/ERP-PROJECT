"""Abonnement et licences (brique C7, cahier v1.1 §5.6, §8.1) : règles pures, sans accès à la base.

Le **statut effectif** est une fonction pure de ``(abonnement, jour)`` : c'est lui qui décide, à chaque
requête, si l'entreprise est servie, servie en lecture seule ou refusée. Aucune coupure ne dépend d'une
tâche planifiée ; le balayage (``SubscriptionService.sweep``) ne fait que *matérialiser* ce que la lecture
sait déjà (statut de l'entreprise, sessions, journal).

Règles (jour = jour UTC, décision n°7 ; l'horloge est toujours injectée) :

- ``essai`` et ``actif`` : accès complet jusqu'à l'échéance INCLUSE ; sans échéance, aucune coupure ;
- le lendemain de l'échéance : ``grace`` (lecture seule) pendant ``delai_grace_jours`` jours, dernier jour
  inclus ; ensuite ``suspendu`` ;
- ``grace`` enregistré : lecture seule ; avec une échéance, il se termine avec la fenêtre de grâce
  (jamais permanent par accident) ; sans échéance, il dure jusqu'au changement manuel ;
- ``suspendu`` et ``resilie`` : accès refusé, quelle que soit l'échéance ;
- sans ligne d'abonnement : traitée comme ``actif`` sans échéance (décision n°3, rétrocompatibilité).

Lien avec ``Entreprise.statut`` : ``suspendu`` et ``resilie`` effectifs -> ``suspendue`` ; tout autre statut
effectif -> ``active`` ; une entreprise ``archivee`` ou ``en_attente_validation`` n'est JAMAIS modifiée.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from vorpal.plateforme.security.clock import as_utc

REFERENCE_TZ = UTC  # décision n°7 : le « jour » est le jour UTC (Lubumbashi = UTC+2, documenté)
REMINDER_LEVELS = (15, 7)  # cahier §5.6 : rappel à 15 puis 7 jours
DEFAULT_GRACE_DAYS = 7

FULL_ACCESS = ("essai", "actif")
REFUSED = ("suspendu", "resilie")


@dataclass(frozen=True)
class SubscriptionState:
    """Ce que la base de contrôle enregistre d'un abonnement."""

    statut: str
    echeance_le: date | None = None
    delai_grace_jours: int = DEFAULT_GRACE_DAYS


#: Entreprise sans ligne d'abonnement (existante avant C7) : comportement inchangé.
IMPLICIT_STATE = SubscriptionState(statut="actif", echeance_le=None)


@dataclass(frozen=True)
class Effective:
    """Statut effectif à un jour donné."""

    statut: str
    stocke: str
    allows_access: bool
    read_only: bool
    jours_restants: int | None
    rappel: int | None
    grace_fin_le: date | None

    @property
    def automatique(self) -> bool:
        """Le statut effectif diffère de celui qui est enregistré (échéance ou grâce dépassée)."""
        return self.statut != self.stocke


def reference_day(now: datetime) -> date:
    """Jour de référence (UTC) d'un instant ; un instant sans fuseau est supposé UTC."""
    return as_utc(now).astimezone(REFERENCE_TZ).date()


def reminder_level(jours_restants: int | None) -> int | None:
    """15 de 15 à 8 jours restants, 7 de 7 à 0, aucun au-delà de 15 ni après l'échéance."""
    if jours_restants is None or jours_restants < 0:
        return None
    for level in sorted(REMINDER_LEVELS):
        if jours_restants <= level:
            return level
    return None


def _make(
    statut: str, state: SubscriptionState, today: date, *, grace_end: date | None = None
) -> Effective:
    refused = statut in REFUSED
    read_only = statut == "grace"
    remaining: int | None = None
    if statut in FULL_ACCESS and state.echeance_le is not None:
        remaining = (state.echeance_le - today).days
    return Effective(
        statut=statut,
        stocke=state.statut,
        allows_access=not refused,
        read_only=read_only,
        jours_restants=remaining,
        rappel=reminder_level(remaining),
        grace_fin_le=grace_end,
    )


def effective_status(state: SubscriptionState, today: date) -> Effective:
    """Statut effectif de ``state`` au jour ``today`` (voir la docstring du module)."""
    if state.statut in REFUSED:
        return _make(state.statut, state, today)
    due = state.echeance_le
    grace_end = due + timedelta(days=state.delai_grace_jours) if due is not None else None
    if state.statut == "grace":
        if grace_end is not None and today > grace_end:
            return _make("suspendu", state, today)
        return _make("grace", state, today, grace_end=grace_end)
    if due is None or today <= due:
        return _make(state.statut, state, today)
    if grace_end is not None and today <= grace_end:
        return _make("grace", state, today, grace_end=grace_end)
    return _make("suspendu", state, today)


def next_company_status(current: str, subscription_status: str) -> str:
    """Statut que ``Entreprise.statut`` doit avoir pour ce statut d'abonnement EFFECTIF.

    Une entreprise qui n'est ni ``active`` ni ``suspendue`` (``archivee``, ``en_attente_validation``)
    est rendue telle quelle : C7 ne l'active, ne la suspend ni ne la réactive jamais.
    """
    if current not in ("active", "suspendue"):
        return current
    return "suspendue" if subscription_status in REFUSED else "active"
