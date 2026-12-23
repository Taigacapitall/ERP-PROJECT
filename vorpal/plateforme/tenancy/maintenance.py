"""Mode maintenance d'une entreprise (brique C4) : un drapeau dans la base de contrôle.

Posé par ``tenancy/migrator.py`` pendant la migration de la base d'une entreprise ; lu par l'API
(``api/maintenance_guard.py``) et par le worker (``jobs/worker.py``). Lecture sans cache : la pose doit
prendre effet à la requête suivante, sinon le délai d'attente avant migration ne garantirait rien.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.control.models import Entreprise


def in_maintenance(db: Session, entreprise_id: str) -> bool:
    return bool(db.scalar(select(Entreprise.maintenance).where(Entreprise.id == entreprise_id)))


def set_maintenance(control: Engine, entreprise_id: str, active: bool) -> None:
    """Ne touche ni ``version`` ni ``modifie_le`` : ce n'est pas une modification du profil (D6)."""
    with Session(control) as db:
        db.execute(
            update(Entreprise).where(Entreprise.id == entreprise_id).values(maintenance=active)
        )
        db.commit()
