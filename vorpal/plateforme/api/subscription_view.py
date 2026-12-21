"""Mise en forme JSON de l'abonnement (brique C7) : décrit ``schemas/subscription.py``."""

from __future__ import annotations

from typing import Any

from vorpal.plateforme.tenancy.subscription import Effective, SubscriptionState


def describe(effective: Effective, state: SubscriptionState | None) -> dict[str, Any]:
    due = state.echeance_le if state is not None else None
    return {
        "statut": effective.statut,
        "statut_stocke": effective.stocke,
        "echeance_le": due.isoformat() if due is not None else None,
        "jours_restants": effective.jours_restants,
        "delai_grace_jours": state.delai_grace_jours if state is not None else 7,
        "grace_fin_le": effective.grace_fin_le.isoformat() if effective.grace_fin_le else None,
        "rappel": effective.rappel,
        "lecture_seule": effective.read_only,
        "acces": effective.allows_access,
        "suivi_enregistre": state is not None,
    }


def notice(effective: Effective) -> dict[str, Any]:
    return {"statut": effective.statut, "lecture_seule": effective.read_only, "rappel": effective.rappel}
