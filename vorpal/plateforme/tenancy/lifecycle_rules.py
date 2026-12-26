"""C6 : règles pures de la suppression différée (aucun accès à la base)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

MIN_DELAY_DAYS = 30
MAX_DELAY_DAYS = 365


@dataclass(frozen=True)
class Deletion:
    requested_at: datetime
    due_at: datetime


def plan_deletion(now: datetime, delay_days: int) -> Deletion:
    if not MIN_DELAY_DAYS <= delay_days <= MAX_DELAY_DAYS:
        raise ValueError(f"Délai de {MIN_DELAY_DAYS} à {MAX_DELAY_DAYS} jours.")
    return Deletion(now, now + timedelta(days=delay_days))


def blockers(
    pending: Deletion | None, *, company_status: str, subscription_status: str | None, now: datetime
) -> list[str]:
    """Raisons qui interdisent la suppression ; liste vide = autorisée (avant sauvegarde)."""
    if pending is None:
        return ["aucune demande de suppression en cours"]
    found = []
    if now < pending.due_at:
        found.append(f"délai non écoulé (possible à partir du {pending.due_at.isoformat()})")
    if company_status != "suspendue":
        found.append(f"l'entreprise est « {company_status} », pas « suspendue »")
    if subscription_status != "resilie":
        found.append("l'abonnement n'est pas résilié")
    return found
