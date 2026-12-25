"""État des vérifications (G4), lu dans ``journal_controle`` : aucune migration.

Module volontairement léger : ``/metrics`` et ``g5_status`` l'importent.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.plateforme.control.models import Entreprise, JournalControle

VERIFIED = "backup.verified"
VERIFY_FAILED = "backup.verify_failed"


def failed_verifications(db: Session) -> list[str]:
    """Slugs dont la DERNIÈRE vérification a échoué."""
    rows = db.execute(
        select(Entreprise.slug, JournalControle.action)
        .join(JournalControle, JournalControle.entreprise_id == Entreprise.id)
        .where(JournalControle.action.in_((VERIFIED, VERIFY_FAILED)))
        .order_by(JournalControle.id)
    ).all()
    latest = {str(slug): str(action) for slug, action in rows}
    return sorted(slug for slug, action in latest.items() if action == VERIFY_FAILED)
