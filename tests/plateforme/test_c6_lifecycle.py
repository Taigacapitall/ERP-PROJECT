"""C6 : aucune suppression accidentelle (base de contrôle réelle, G3/G4 et destruction simulés)."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Entreprise, Sauvegarde
from vorpal.plateforme.tenancy.lifecycle import LifecycleService
from vorpal.plateforme.tenancy.subscription_service import SubscriptionService


class World:
    def __init__(self, engine: Engine, clock: FakeClock, verified: bool = True) -> None:
        self.engine, self.clock, self.verified = engine, clock, verified
        self.dropped: list[str] = []
        with Session(engine) as db:
            row = Entreprise(slug="acme", nom="acme", statut="active", nom_base="vt_acme",
                             etat_provisionnement="termine")  # fmt: skip
            db.add(row)
            db.commit()
            self.id = row.id
        subs = SubscriptionService(engine, clock=clock)
        self.service = LifecycleService(
            engine, subs, backups=self, restorer=self, drop_database=self.dropped.append, clock=clock
        )

    # doublures G3 / G4
    def company(self, *, entreprise_id: str) -> SimpleNamespace:
        return SimpleNamespace(id=entreprise_id, slug="acme", database="vt_acme")

    def backup(self, company: SimpleNamespace) -> SimpleNamespace:
        with Session(self.engine) as db:
            row = Sauvegarde(entreprise_id=company.id, chemin="x", statut="terminee")
            db.add(row)
            db.commit()
            return SimpleNamespace(id=row.id)

    def verify(self, backup_id: str) -> SimpleNamespace:
        if self.verified:
            with Session(self.engine) as db:
                db.get(Sauvegarde, backup_id).statut = "verifiee"  # type: ignore[union-attr]
                db.commit()
        return SimpleNamespace(ok=self.verified)

    def export(self, company: SimpleNamespace, destination: Path) -> None:
        destination.write_bytes(b"zip")

    def lock(self, entreprise_id: str) -> nullcontext[None]:
        return nullcontext()

    def kept_databases(self, slug: str) -> list[str]:
        return ["vt_acme__avant"]

    # raccourcis
    def request(self) -> None:
        self.service.suspend(self.id, operateur="josh", motif="impayé")
        self.service.request_deletion(self.id, operateur="josh", motif="fin", confirm="acme")

    def execute(self, folder: Path) -> None:
        self.service.execute_deletion(self.id, operateur="josh", confirm="acme", export_dir=folder)

    def status(self) -> str:
        with Session(self.engine) as db:
            return db.get(Entreprise, self.id).statut  # type: ignore[union-attr]


def test_too_early_then_allowed(migrated: Engine, clock: FakeClock, tmp_path: Path) -> None:
    world = World(migrated, clock)
    world.request()
    with pytest.raises(ValidationError):
        world.execute(tmp_path)
    assert world.dropped == []
    clock.now += timedelta(days=30)
    world.execute(tmp_path)
    assert world.dropped == ["vt_acme__avant", "vt_acme"]
    assert world.status() == "archivee"
    assert len(list(tmp_path.glob("*.zip"))) == 1


def test_unverified_backup_deletes_nothing(migrated: Engine, clock: FakeClock, tmp_path: Path) -> None:
    world = World(migrated, clock, verified=False)
    world.request()
    clock.now += timedelta(days=30)
    with pytest.raises(ValidationError):
        world.execute(tmp_path)
    assert world.dropped == [] and world.status() == "suspendue"


def test_cancel_then_nothing_to_execute(migrated: Engine, clock: FakeClock, tmp_path: Path) -> None:
    world = World(migrated, clock)
    world.request()
    with pytest.raises(ValidationError):
        world.service.reactivate(world.id, operateur="josh", motif="trop tôt")
    world.service.cancel_deletion(world.id, operateur="josh", motif="erreur")
    clock.now += timedelta(days=30)
    with pytest.raises(ValidationError):
        world.execute(tmp_path)
    world.service.reactivate(world.id, operateur="josh", motif="payé")
    assert world.status() == "active" and world.dropped == []


def test_wrong_confirmation_and_short_delay(migrated: Engine, clock: FakeClock) -> None:
    world = World(migrated, clock)
    world.service.suspend(world.id, operateur="josh", motif="impayé")
    for confirm, days in (("acm", 30), ("acme", 1)):
        with pytest.raises(ValidationError):
            world.service.request_deletion(
                world.id, operateur="josh", motif="fin", confirm=confirm, delay_days=days
            )
    assert world.service.pending(world.id) is None
