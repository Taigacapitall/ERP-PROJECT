"""Conservation et fraîcheur des sauvegardes.

La politique d'une entreprise est la DERNIÈRE ligne ``backup.policy.set`` du journal de contrôle (aucune
migration ; chaque changement reste tracé). Fraîcheur : lue par ``g5_status`` et ``/metrics``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Entreprise, JournalControle, Sauvegarde
from vorpal.plateforme.security.clock import as_utc

SUCCESS = ("terminee", "verifiee")
POLICY_ACTION = "backup.policy.set"
MAX_AGE = timedelta(hours=26)
SAFETY_EVERY = timedelta(days=7)  # sauvegarde de sécurité, non désactivable
_BOUNDS = {"daily": (1, 31), "weekly": (0, 52), "monthly": (0, 36)}  # fixées par Vorpal


@dataclass(frozen=True)
class Policy:
    daily: int = 7
    weekly: int = 8
    monthly: int = 3
    auto: bool = True

    def __post_init__(self) -> None:
        for name, (low, high) in _BOUNDS.items():
            if not low <= getattr(self, name) <= high:
                raise ValidationError(f"{name} doit être compris entre {low} et {high}.", code="invalid_policy")


def read_policy(db: Session, entreprise_id: str) -> Policy:
    details = db.scalars(
        select(JournalControle.details)
        .where(JournalControle.entreprise_id == entreprise_id, JournalControle.action == POLICY_ACTION)
        .order_by(JournalControle.id.desc())
        .limit(1)
    ).first()
    if not details:
        return Policy()
    return Policy(**{k: v for k, v in details.items() if k in asdict(Policy())})


def kept(backups: Sequence[Sauvegarde], policy: Policy) -> set[str]:
    """Identifiants à conserver parmi des sauvegardes RÉUSSIES."""
    ordered = sorted(backups, key=lambda b: as_utc(b.cree_le), reverse=True)
    keep: set[str] = set()
    if ordered:
        keep.add(ordered[0].id)  # jamais la dernière réussie
    verified = next((b for b in ordered if b.statut == "verifiee"), None)
    if verified is not None:
        keep.add(verified.id)  # ni la dernière vérifiée
    for limit, period in (
        (policy.daily, lambda d: d.date()),
        (policy.weekly, lambda d: tuple(d.isocalendar())[:2]),
        (policy.monthly, lambda d: (d.year, d.month)),
    ):
        seen: set[object] = set()
        for backup in ordered:
            bucket = period(as_utc(backup.cree_le))
            if bucket not in seen and len(seen) < limit:
                seen.add(bucket)
                keep.add(backup.id)
    return keep


def stale_companies(db: Session, now: datetime) -> tuple[list[str], float]:
    """(slugs en retard, âge en secondes de la plus ancienne « dernière sauvegarde »)."""
    last = dict(
        db.execute(
            select(Sauvegarde.entreprise_id, func.max(Sauvegarde.cree_le))
            .where(Sauvegarde.statut.in_(SUCCESS))
            .group_by(Sauvegarde.entreprise_id)
        ).all()
    )
    companies = db.execute(
        select(Entreprise.id, Entreprise.slug, Entreprise.cree_le)
        .where(Entreprise.statut == "active", Entreprise.etat_provisionnement == "termine")
        .order_by(Entreprise.slug)
    ).all()
    late: list[str] = []
    oldest = 0.0
    for entreprise_id, slug, created in companies:
        age = now - as_utc(last.get(entreprise_id) or created)  # jamais sauvegardée : depuis sa création
        oldest = max(oldest, age.total_seconds())
        limit = MAX_AGE if read_policy(db, entreprise_id).auto else SAFETY_EVERY + timedelta(days=1)
        if age > limit:
            late.append(slug)
    return late, oldest
