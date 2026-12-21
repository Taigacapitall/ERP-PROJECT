"""Brique C7 : interface d'exploitation (script en ligne de commande) et abonnement des nouvelles entreprises.

Le script s'exécute avec les identifiants de la base (comme ``d7_migrate_tenants.py``) : aucun compte
opérateur n'existe (décision n°1). Chaque changement exige un opérateur nommé et un motif ; l'opérateur
est journalisé dans ``details.operateur``.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Abonnement, Entreprise, JournalLicence
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.provisioner import ProvisioningError, TenantProvisioner

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "c7_subscription.py"
TODAY = date(2026, 11, 29)
ADMIN = "boss@exemple.cd"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("c7_subscription", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def two_companies(migrated: Engine) -> dict[str, str]:
    ids: dict[str, str] = {}
    with Session(migrated) as db:
        for slug in ("acme", "beta"):
            company = Entreprise(slug=slug, nom=slug.upper(), statut="active")
            db.add(company)
            db.flush()
            ids[slug] = company.id
        db.commit()
    return ids


def run(
    migrated: Engine, clock: FakeClock, *argv: str, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str, str]:
    code = load_script().main(list(argv), engine=migrated, clock=clock)
    out = capsys.readouterr()
    return code, out.out, out.err


def rows(migrated: Engine, entreprise_id: str) -> list[JournalLicence]:
    with Session(migrated) as db:
        found = db.scalars(
            select(JournalLicence).where(JournalLicence.entreprise_id == entreprise_id).order_by(JournalLicence.id)
        ).all()
        db.expunge_all()
        return list(found)


# -- interface d'exploitation ----------------------------------------------------------------------------------------
def test_set_requires_an_operator_and_a_reason(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as info:  # argparse : option obligatoire absente
        load_script().main(["set", "--entreprise", "acme", "--statut", "suspendu"], engine=migrated, clock=clock)
    assert info.value.code == 2
    capsys.readouterr()
    code, _out, err = run(
        migrated, clock, "set", "--entreprise", "acme", "--operateur", "josh", "--motif", "  ",
        "--statut", "suspendu", capsys=capsys,
    )
    assert code == 1 and "motif" in err.lower()
    assert rows(migrated, two_companies["acme"]) == []


def test_set_suspends_reactivates_and_journals_the_operator(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        migrated, clock, "set", "--entreprise", "acme", "--operateur", "josh",
        "--motif", "impayé de décembre", "--statut", "suspendu", capsys=capsys,
    )
    assert code == 0 and "suspendue" in out
    with Session(migrated) as db:
        assert db.scalar(select(Entreprise.statut).where(Entreprise.slug == "acme")) == "suspendue"
        assert db.scalar(select(Entreprise.statut).where(Entreprise.slug == "beta")) == "active"
    code, out, _ = run(
        migrated, clock, "set", "--entreprise", "acme", "--operateur", "josh",
        "--motif", "paiement reçu", "--statut", "actif",
        "--echeance", str(TODAY + timedelta(days=30)), capsys=capsys,
    )
    assert code == 0
    events = rows(migrated, two_companies["acme"])
    assert events[0].evenement == "subscription_created"
    assert events[0].details["statut"] == "suspendu"
    status = [j for j in events if j.evenement == "status_changed"]
    assert [(j.details["avant"], j.details["apres"]) for j in status] == [("suspendu", "actif")]
    assert all(j.details["operateur"] == "josh" and j.acteur_id is None for j in events)
    assert rows(migrated, two_companies["beta"]) == []


def test_repeating_a_command_is_idempotent(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("set", "--entreprise", "acme", "--operateur", "josh", "--motif", "m", "--statut", "grace")
    assert run(migrated, clock, *args, capsys=capsys)[0] == 0
    before = len(rows(migrated, two_companies["acme"]))
    code, out, _ = run(migrated, clock, *args, capsys=capsys)
    assert code == 0 and "aucun changement" in out.lower()
    assert len(rows(migrated, two_companies["acme"])) == before


def test_unknown_company_and_invalid_status_are_refused_cleanly(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out, err = run(
        migrated, clock, "set", "--entreprise", "inconnue", "--operateur", "josh", "--motif", "m",
        "--statut", "actif", capsys=capsys,
    )
    assert code == 1 and "inconnue" in err
    with pytest.raises(SystemExit):
        load_script().main(
            ["set", "--entreprise", "acme", "--operateur", "josh", "--motif", "m", "--statut", "gratuit"],
            engine=migrated, clock=clock,
        )


def test_show_and_list_report_the_effective_status(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    run(
        migrated, clock, "set", "--entreprise", "acme", "--operateur", "josh", "--motif", "m",
        "--statut", "actif", "--echeance", str(TODAY - timedelta(days=2)), capsys=capsys,
    )
    code, out, _ = run(migrated, clock, "show", "--entreprise", "acme", "--json", capsys=capsys)
    data = json.loads(out)
    assert code == 0 and (data["statut_stocke"], data["statut"], data["lecture_seule"]) == ("actif", "grace", True)
    code, out, _ = run(migrated, clock, "list", "--json", capsys=capsys)
    by_slug: dict[str, Any] = {r["slug"]: r for r in json.loads(out)}
    assert by_slug["acme"]["statut"] == "grace" and by_slug["beta"]["suivi_enregistre"] is False
    assert by_slug["beta"]["statut"] == "actif"  # sans ligne : traitée comme active (décision n°3)


def test_sweep_applies_and_dry_run_only_reports(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    with Session(migrated) as db:
        db.add(Abonnement(entreprise_id=two_companies["acme"], statut="actif", echeance_le=TODAY - timedelta(days=30)))
        db.commit()
    code, out, _ = run(migrated, clock, "sweep", "--dry-run", capsys=capsys)
    assert code == 0 and "acme" in out
    with Session(migrated) as db:
        assert db.scalar(select(Abonnement.statut)) == "actif"
        assert db.scalar(select(Entreprise.statut).where(Entreprise.slug == "acme")) == "active"
    assert rows(migrated, two_companies["acme"]) == []
    code, out, _ = run(migrated, clock, "sweep", "--operateur", "cron", capsys=capsys)
    assert code == 0
    with Session(migrated) as db:
        assert db.scalar(select(Abonnement.statut)) == "suspendu"
        assert db.scalar(select(Entreprise.statut).where(Entreprise.slug == "acme")) == "suspendue"
    assert {j.details["operateur"] for j in rows(migrated, two_companies["acme"])} == {"cron"}
    code, out, _ = run(migrated, clock, "sweep", capsys=capsys)
    assert code == 0 and "aucun changement" in out.lower()


def test_the_script_never_prints_a_connection_url(
    migrated: Engine, clock: FakeClock, two_companies: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out, err = run(migrated, clock, "list", capsys=capsys)
    assert "postgresql" not in (out + err).lower() and "sqlite" not in (out + err).lower()


# -- provisionnement ---------------------------------------------------------------------------------------------------
@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> SqliteFileStrategy:
    return SqliteFileStrategy(tmp_path)


def count_subscriptions(migrated: Engine) -> int:
    with Session(migrated) as db:
        return int(db.scalar(select(func.count()).select_from(Abonnement)) or 0)


def test_a_new_company_receives_a_trial_subscription_without_due_date(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, load_catalog())
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    with Session(migrated) as db:
        company = db.scalars(select(Entreprise).where(Entreprise.slug == "acme")).one()
        sub = db.scalars(select(Abonnement).where(Abonnement.entreprise_id == company.id)).one()
        assert (sub.statut, sub.echeance_le) == ("essai", None)
        events = db.scalars(select(JournalLicence).where(JournalLicence.entreprise_id == company.id)).all()
    assert [e.evenement for e in events] == ["subscription_created"]
    assert events[0].details["source"] == "provisionnement"


def test_each_company_gets_its_own_subscription_and_a_second_call_adds_none(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, load_catalog())
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    prov.provision_new("beta", "BETA", admin_email="b@exemple.cd", admin_nom="Boss B")
    assert count_subscriptions(migrated) == 2
    with Session(migrated) as db:
        acme = db.scalars(select(Entreprise).where(Entreprise.slug == "acme")).one()
    prov.provision(acme.id, admin_email=ADMIN, admin_nom="Boss")  # déjà provisionnée : sans effet
    assert count_subscriptions(migrated) == 2


class Boom:
    def __init__(self, at: str) -> None:
        self.at, self.fired = at, False

    def __call__(self, step: str) -> None:
        if step == self.at and not self.fired:
            self.fired = True
            raise RuntimeError("panne simulée")


@pytest.mark.parametrize("step", ["schema", "finalisation", "finalisation:commit"])
def test_a_failed_provisioning_leaves_no_subscription_and_resuming_creates_exactly_one(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService, step: str
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, load_catalog(), step_hook=Boom(step))
    with pytest.raises(ProvisioningError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert count_subscriptions(migrated) == 0  # jamais d'abonnement pour une entreprise à moitié créée
    with Session(migrated) as db:
        failed = db.scalars(select(Entreprise).where(Entreprise.slug == "acme")).one()
    prov.provision(failed.id, admin_email=ADMIN, admin_nom="Boss")
    assert count_subscriptions(migrated) == 1
