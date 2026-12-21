"""Lecture de l'état des abonnements pour l'exploitation (brique C7) : un tableau par entreprise."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import NotFoundError
from vorpal.plateforme.control.models import Abonnement, Entreprise
from vorpal.plateforme.tenancy.subscription import (
    IMPLICIT_STATE,
    Effective,
    SubscriptionState,
    effective_status,
)


@dataclass(frozen=True)
class Overview:
    entreprise_id: str
    slug: str
    statut_entreprise: str
    state: SubscriptionState | None
    effective: Effective

    def as_dict(self) -> dict[str, Any]:
        state = self.state
        return {
            "slug": self.slug,
            "statut_entreprise": self.statut_entreprise,
            "statut": self.effective.statut,
            "statut_stocke": self.effective.stocke,
            "echeance_le": state.echeance_le.isoformat() if state and state.echeance_le else None,
            "delai_grace_jours": state.delai_grace_jours if state else IMPLICIT_STATE.delai_grace_jours,
            "jours_restants": self.effective.jours_restants,
            "rappel": self.effective.rappel,
            "lecture_seule": self.effective.read_only,
            "acces": self.effective.allows_access,
            "suivi_enregistre": state is not None,
        }


def overviews(engine: Engine, today: date, slug: str | None = None) -> list[Overview]:
    """Toutes les entreprises (ou une seule), triées par slug ; ``NotFoundError`` si ``slug`` est inconnu."""
    stmt = select(Entreprise, Abonnement).outerjoin(
        Abonnement, Abonnement.entreprise_id == Entreprise.id
    ).order_by(Entreprise.slug)
    if slug is not None:
        stmt = stmt.where(Entreprise.slug == slug)
    with Session(engine) as db:
        found = [
            Overview(
                company.id,
                company.slug,
                company.statut,
                state := (
                    SubscriptionState(row.statut, row.echeance_le, row.delai_grace_jours) if row else None
                ),
                effective_status(state or IMPLICIT_STATE, today),
            )
            for company, row in db.execute(stmt).all()
        ]
    if slug is not None and not found:
        raise NotFoundError(f"Entreprise inconnue : {slug}.", code="company_not_found")
    return found
