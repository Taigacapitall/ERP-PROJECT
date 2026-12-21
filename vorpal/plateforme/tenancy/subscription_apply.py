"""Application d'un changement d'abonnement (brique C7) : ligne, entreprise, sessions et journal en un bloc.

``apply_change`` ne valide jamais la transaction (``flush`` seulement) : l'appelant la valide ou l'annule
(le balayage ``--dry-run`` l'annule). Tout ce qui change est écrit dans ``journal_licences`` AVEC l'ancien
état, le nouvel état, le motif et l'opérateur : aucune transition silencieuse.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Abonnement, Entreprise, JournalLicence
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.sessions import revoke_company_sessions
from vorpal.plateforme.tenancy.subscription import (
    DEFAULT_GRACE_DAYS,
    Effective,
    SubscriptionState,
    effective_status,
    next_company_status,
    reference_day,
)

_OPERATOR = re.compile(r"[A-Za-z0-9._@ -]{1,64}")
MAX_REASON = 500


@dataclass(frozen=True)
class ChangeResult:
    entreprise_id: str
    slug: str
    avant: SubscriptionState | None
    apres: SubscriptionState
    effectif: Effective
    entreprise_avant: str
    entreprise_apres: str
    sessions_revoquees: int
    evenements: tuple[str, ...]

    @property
    def changed(self) -> bool:
        return bool(self.evenements)


def state_of(row: Abonnement | None) -> SubscriptionState | None:
    if row is None:
        return None
    return SubscriptionState(row.statut, row.echeance_le, row.delai_grace_jours)


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def check_operator(value: str) -> str:
    name = value.strip()
    if not _OPERATOR.fullmatch(name):
        raise ValidationError(
            "Nom d'opérateur obligatoire (1 à 64 caractères simples : lettres, chiffres, . _ @ - et espace).",
            code="operator_required",
        )
    return name


def check_reason(value: str) -> str:
    reason = value.strip()
    if not reason or len(reason) > MAX_REASON:
        raise ValidationError(
            f"Le motif est obligatoire ({MAX_REASON} caractères au plus).", code="reason_required"
        )
    return reason


def ensure_subscription(db: Session, entreprise_id: str, *, now: datetime) -> bool:
    """Crée l'abonnement ``essai`` (sans échéance) d'une nouvelle entreprise ; sans effet s'il existe.

    Appelé par le provisionnement DANS sa transaction de finalisation : tout ou rien, reprise sans doublon
    (l'unicité par entreprise est aussi garantie par la base). Renvoie ``True`` si la ligne a été créée.
    """
    if db.scalar(select(Abonnement.id).where(Abonnement.entreprise_id == entreprise_id)) is not None:
        return False
    db.add(
        Abonnement(
            entreprise_id=entreprise_id, statut="essai", echeance_le=None,
            delai_grace_jours=DEFAULT_GRACE_DAYS, modifie_le=now,
        )
    )
    db.add(
        JournalLicence(
            entreprise_id=entreprise_id,
            evenement="subscription_created",
            details={
                "statut": "essai", "echeance_le": None, "delai_grace_jours": DEFAULT_GRACE_DAYS,
                "motif": "Création de l'entreprise", "source": "provisionnement",
                "operateur": "provisionnement",
            },
            cree_le=now,
        )
    )
    db.flush()
    return True


def apply_change(
    db: Session,
    company: Entreprise,
    row: Abonnement | None,
    avant: SubscriptionState | None,
    target: SubscriptionState,
    *,
    motif: str,
    operateur: str,
    auto: bool,
    now: datetime,
) -> ChangeResult:
    now = as_utc(now)
    base = {"motif": motif, "source": "automatique" if auto else "operateur", "operateur": operateur}
    events: list[tuple[str, dict[str, Any]]] = []
    if row is None:
        db.add(
            Abonnement(
                entreprise_id=company.id, statut=target.statut, echeance_le=target.echeance_le,
                delai_grace_jours=target.delai_grace_jours, modifie_le=now,
            )
        )
        events.append(
            (
                "subscription_created",
                {"statut": target.statut, "echeance_le": _iso(target.echeance_le),
                 "delai_grace_jours": target.delai_grace_jours},
            )
        )
    elif avant is not None:
        if target.statut != avant.statut:
            name = "auto_transition" if auto else "status_changed"
            events.append((name, {"avant": avant.statut, "apres": target.statut}))
        if target.echeance_le != avant.echeance_le:
            events.append(
                ("due_date_changed", {"avant": _iso(avant.echeance_le), "apres": _iso(target.echeance_le)})
            )
        if target.delai_grace_jours != avant.delai_grace_jours:
            events.append(
                ("grace_changed", {"avant": avant.delai_grace_jours, "apres": target.delai_grace_jours})
            )
        if events:
            row.statut, row.echeance_le = target.statut, target.echeance_le
            row.delai_grace_jours, row.modifie_le = target.delai_grace_jours, now
    effective = effective_status(target, reference_day(now))
    wanted = next_company_status(company.statut, effective.statut)
    before = company.statut
    revoked = revoke_company_sessions(db, company.id, now=now) if wanted == "suspendue" else 0
    if wanted != before:
        company.statut, company.modifie_le = wanted, now
        events.append(
            ("company_status_changed", {"avant": before, "apres": wanted, "sessions_revoquees": revoked})
        )
    elif revoked:
        events.append(("sessions_revoked", {"sessions_revoquees": revoked}))
    for name, details in events:
        db.add(
            JournalLicence(
                entreprise_id=company.id, evenement=name, details={**details, **base}, cree_le=now
            )
        )
    db.flush()
    return ChangeResult(
        entreprise_id=company.id, slug=company.slug, avant=avant, apres=target, effectif=effective,
        entreprise_avant=before, entreprise_apres=wanted, sessions_revoquees=revoked,
        evenements=tuple(name for name, _ in events),
    )
