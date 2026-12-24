"""Brique C5 : migration 0008, octroi d'ouverture au provisionnement et script d'exploitation."""

from __future__ import annotations

import importlib.util
import re
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import (
    Appartenance,
    Entreprise,
    OctroiSupport,
    Utilisateur,
)
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security import support
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.security.totp import has_active_factor, totp_code
from vorpal.plateforme.tenancy.provisioner import ProvisioningError, TenantProvisioner

ROOT = Path(__file__).resolve().parents[2]
ADMIN = "boss@exemple.cd"
OPERATOR = "operateur@vorpal.cd"
ADDED = {
    "utilisateurs": "operateur_vorpal",
    "entreprises": "support_autorise",
    "octrois_support": "ecriture",
}


def columns(engine: Engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


# -- migration -----------------------------------------------------------------------------------
def test_migration_0008_up_and_down_keeps_rows(engine: Engine) -> None:
    migrate.upgrade(engine, "0007")
    before = {table: columns(engine, table) for table in ADDED}
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0008"
    assert all(columns(engine, t) == before[t] | {c} for t, c in ADDED.items())
    with Session(engine) as db:
        db.add(Entreprise(slug="acme", nom="ACME"))
        db.commit()
        assert db.scalars(select(Entreprise.support_autorise)).one() is True
    migrate.downgrade(engine, "0007")
    assert {table: columns(engine, table) for table in ADDED} == before
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0008"


# -- provisionnement -----------------------------------------------------------------------------
class Once:
    def __init__(self, at: str) -> None:
        self.at, self.fired = at, False

    def __call__(self, step: str) -> None:
        if step == self.at and not self.fired:
            self.fired = True
            raise RuntimeError("panne simulée")


def add_operator_row(engine: Engine, hasher: PasswordService) -> None:
    with Session(engine) as db:
        user = create_user(db, email=OPERATOR, nom="Support", password=GOOD_PASSWORD, hasher=hasher)
        user.operateur_vorpal = True
        db.commit()


def provisioner(
    engine: Engine, tmp_path: Path, hasher: PasswordService, **kwargs: Any
) -> TenantProvisioner:
    box = SecretBox(KeyRing.from_entries([generate_master_key("k1")]))
    return TenantProvisioner(
        engine, SqliteFileStrategy(tmp_path), box, hasher, load_catalog(), **kwargs
    )


def grants(engine: Engine) -> list[OctroiSupport]:
    with Session(engine) as db:
        rows = list(db.scalars(select(OctroiSupport)))
        db.expunge_all()
        return rows


def test_opening_grants_seven_days_read_only_once(
    migrated: Engine, tmp_path: Path, hasher: PasswordService, clock: FakeClock
) -> None:
    add_operator_row(migrated, hasher)
    prov = provisioner(
        migrated, tmp_path, hasher, clock=clock, support_operator=OPERATOR,
        step_hook=Once("finalisation:commit"),
    )
    with pytest.raises(ProvisioningError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert grants(migrated) == []  # tout ou rien
    for _ in range(2):  # reprise, puis appel sur une entreprise déjà provisionnée
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    (grant,) = grants(migrated)
    assert grant.ecriture is False and grant.revoque_le is None
    assert as_utc(grant.debut_le) == clock()
    assert as_utc(grant.fin_le) - as_utc(grant.debut_le) == timedelta(days=7)
    with Session(migrated) as db:
        owner = db.scalars(select(Utilisateur).where(Utilisateur.email == ADMIN)).one()
        assert grant.accorde_par == owner.id
        assert db.scalars(select(Appartenance.utilisateur_id)).all() == [owner.id]


@pytest.mark.parametrize("configured", ["", "inconnu@vorpal.cd"])
def test_no_known_operator_means_no_grant(
    migrated: Engine, tmp_path: Path, hasher: PasswordService, configured: str
) -> None:
    add_operator_row(migrated, hasher)
    prov = provisioner(migrated, tmp_path, hasher, support_operator=configured)
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert grants(migrated) == []


def test_the_operator_comes_from_the_environment(
    migrated: Engine, tmp_path: Path, hasher: PasswordService, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_operator_row(migrated, hasher)
    monkeypatch.setenv("VORPAL_SUPPORT_OPERATOR", OPERATOR)
    provisioner(migrated, tmp_path, hasher).provision_new(
        "acme", "ACME", admin_email=ADMIN, admin_nom="Boss"
    )
    assert len(grants(migrated)) == 1


def test_an_operator_cannot_be_the_company_administrator(
    migrated: Engine, tmp_path: Path, hasher: PasswordService
) -> None:
    add_operator_row(migrated, hasher)
    with pytest.raises(ProvisioningError):
        provisioner(migrated, tmp_path, hasher).provision_new(
            "acme", "ACME", admin_email=OPERATOR, admin_nom="X"
        )
    with Session(migrated) as db:
        assert db.scalars(select(Appartenance)).all() == []


# -- script d'exploitation -----------------------------------------------------------------------
def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("c5_support", ROOT / "scripts" / "c5_support.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_enrolls_revokes_and_removes(tmp_path: Path, clock: FakeClock) -> None:
    url = f"sqlite:///{tmp_path / 'control.db'}"
    engine = create_engine(url)
    migrate.upgrade(engine)
    env = {"VORPAL_CONTROL_DATABASE_URL": url, "VORPAL_MASTER_KEY": generate_master_key("k1")}
    script = load_script()
    printed: list[str] = []

    def answer(_prompt: str) -> str:
        secret = next(re.search(r": (\S+)$", line) for line in printed if "Secret TOTP" in line)
        assert secret is not None
        return totp_code(secret.group(1), clock())

    def run(*argv: str, ask: Any = answer) -> int:
        return int(script.main(list(argv), env=env, ask=ask, out=printed.append, clock=clock))

    assert run("ajouter", OPERATOR, ask=lambda _p: "000000x") == 1  # code faux : rien n'est écrit
    with Session(engine) as db:
        assert db.scalars(select(Utilisateur)).all() == []
    printed.clear()
    assert run("ajouter", OPERATOR) == 0, printed
    with Session(engine) as db:
        user = db.scalars(select(Utilisateur)).one()
        assert user.operateur_vorpal and has_active_factor(db, user.id)
        company = Entreprise(slug="acme", nom="ACME")
        db.add(company)
        db.flush()
        support.create_grant(
            db, entreprise_id=company.id, granted_by=user.id, operator_id=user.id,
            reason="x", duration=timedelta(hours=1), write=False, now=clock(),
        )
        db.commit()
    printed.clear()
    assert run("lister") == 0 and printed == [f"{OPERATOR}  (TOTP actif)"]
    assert run("revoquer", "acme") == 0 and "1 octroi(s)" in printed[-1]
    assert run("retirer", OPERATOR) == 0
    assert run("retirer", OPERATOR) == 1
    with Session(engine) as db:
        assert db.scalars(select(Utilisateur.operateur_vorpal)).one() is False
        assert db.scalars(select(OctroiSupport.revoque_le)).one() is not None
    engine.dispose()
