"""Réponses C7 « abonnement » : ``GET /subscription`` et l'avis minimal porté par ``/auth/me``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDate, ResponseModel

SubscriptionStatus = Literal["essai", "actif", "grace", "suspendu", "resilie"]  # = ABONNEMENT_STATUTS


class SubscriptionOut(ResponseModel):
    statut: SubscriptionStatus  # statut EFFECTIF aujourd'hui
    statut_stocke: SubscriptionStatus  # statut enregistré (peut retarder sur l'effectif jusqu'au balayage)
    echeance_le: IsoDate | None
    jours_restants: int | None  # seulement tant que l'accès est complet et qu'une échéance existe
    delai_grace_jours: int
    grace_fin_le: IsoDate | None  # dernier jour de lecture seule
    rappel: Literal[15, 7] | None  # rappel à afficher (15 puis 7 jours), sinon null
    lecture_seule: bool
    acces: bool  # false : suspendu ou résilié
    suivi_enregistre: bool  # false : aucune ligne d'abonnement (traitée comme active)


class SubscriptionNotice(ResponseModel):
    """Ce que tout membre voit de l'abonnement (bandeau) : pas de dates, pas de montants."""

    statut: SubscriptionStatus
    lecture_seule: bool
    rappel: Literal[15, 7] | None
