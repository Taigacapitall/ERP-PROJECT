"""Tests de vorpal.plateforme.tenancy.provisioner (brique C2), orchestration sur doublure SQLite.

La base de contrôle tourne sur SQLite ET PostgreSQL (fixture ``migrated``) ; l'espace de l'entreprise
est une doublure SQLite (le PostgreSQL réel est testé dans ``test_tenancy_postgres.py``).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from tests.plateforme.test_runtime import catalog_with_factory_dgi
from vorpal.core.errors import ConflictError, NotFoundError, ValidationError
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Appartenance, Entreprise, Role, Utilisateur
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import (
    KeyRing,
    SecretBox,
    SecretDecryptionError,
    generate_master_key,
)
from vorpal.plateforme.tenancy.provisioner import (
    LOCK_TTL,
    ProvisioningError,
    ProvisioningInProgressError,
    TenantProvisioner,
    default_module_factory,
)

ADMIN = "boss@exemple.cd"
STEPS = ["reserve", "role", "base", "schema", "finalisation", "finalisation:commit"]


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> SqliteFileStrategy:
    return SqliteFileStrategy(tmp_path)


class Boom:
    """Hook d'étape qui échoue une seule fois à l'étape voulue."""

    def __init__(self, at: str) -> None:
        self.at = at
        self.fired = False

    def __call__(self, step: str) -> None:
        if step == self.at and not self.fired:
            self.fired = True
            raise RuntimeError("panne simulée")


def make(
    engine: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    **kwargs: Any,
) -> TenantProvisioner:
    return TenantProvisioner(engine, strategy, box, hasher, load_catalog(), **kwargs)


def company(engine: Engine, slug: str) -> Entreprise:
    with Session(engine) as s:
        row = s.scalars(select(Entreprise).where(Entreprise.slug == slug)).one()
        s.expunge(row)
        return row


def count(engine: Engine, model: type) -> int:
    with Session(engine) as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


def versions(strategy: SqliteFileStrategy, name: str) -> dict[str, int]:
    eng = strategy.connect(name, strategy.roles[name])
    try:
        with eng.connect() as conn:
            rows = conn.execute(text("SELECT module_name, version FROM vorpal_schema_versions"))
            return {str(r[0]): int(r[1]) for r in rows}
    finally:
        eng.dispose()


# -- création complète ----------------------------------------------------------------------------
def test_provision_complete(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    started = time.perf_counter()
    prov = make(migrated, strategy, box, hasher)
    result = prov.provision_new("acme", "ACME SARL", admin_email=ADMIN, admin_nom="Boss")
    assert time.perf_counter() - started < 60  # cible du cahier §6.2

    assert result.nom_base == "vorpal_acme"
    assert result.deja_provisionnee is False
    assert result.admin_temporary_password
    assert result.admin_temporary_password not in repr(result)
    assert {"ventes", "achats", "stock", "comptabilite"} <= set(result.modules)
    assert "dgi" not in result.modules  # I4 : activation manuelle
    assert "comptabilite_odoo" not in result.modules  # archivé

    row = company(migrated, "acme")
    assert (row.statut, row.etat_provisionnement, row.derniere_erreur) == ("active", "termine", None)
    assert row.provisionnement_verrou_le is None
    assert row.modules_actifs == list(result.modules)

    seen = versions(strategy, "vorpal_acme")
    assert seen["plateforme"] == LATEST_TENANT_VERSION  # G1 (audit, événements) + D7 (journal des changements)
    assert {"ventes", "achats", "stock", "comptabilite"} <= set(seen)

    with Session(migrated) as s:
        roles = s.scalars(select(Role).where(Role.entreprise_id == row.id)).all()
        assert len(roles) == 7
        owner = next(r for r in roles if r.code == "proprietaire")
        user = s.scalars(select(Utilisateur).where(Utilisateur.email == ADMIN)).one()
        assert user.mot_de_passe_temporaire is True
        assert hasher.verify(user.mot_de_passe_hash or "", result.admin_temporary_password)
        member = s.scalars(select(Appartenance).where(Appartenance.entreprise_id == row.id)).one()
        assert (member.utilisateur_id, member.role_id) == (user.id, owner.id)


def test_credentials_are_encrypted_with_company_context(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    make(migrated, strategy, box, hasher).provision_new(
        "acme", "ACME", admin_email=ADMIN, admin_nom="Boss"
    )
    row = company(migrated, "acme")
    token = row.identifiants_chiffres or ""
    password = strategy.roles["vorpal_acme"]
    assert token.startswith("vs1.") and password not in token
    assert box.decrypt_text(token, f"entreprise:{row.id}:base") == password
    with pytest.raises(SecretDecryptionError):  # contexte d'une autre entreprise refusé
        box.decrypt_text(token, "entreprise:autre:base")


def test_second_call_is_a_noop(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    calls = list(strategy.calls)
    again = prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert again.deja_provisionnee is True
    assert again.admin_temporary_password is None
    assert strategy.calls == calls  # aucune opération d'infrastructure
    assert count(migrated, Utilisateur) == 1


# -- échec à chaque étape puis reprise ------------------------------------------------------------
@pytest.mark.parametrize("step", STEPS)
def test_failure_at_each_step_then_resume(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    step: str,
) -> None:
    prov = make(migrated, strategy, box, hasher, step_hook=Boom(step))
    with pytest.raises(ProvisioningError) as caught:
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert caught.value.code == "provisioning_failed"

    failed = company(migrated, "acme")
    assert failed.etat_provisionnement == "echec"
    assert failed.statut == "en_attente_validation"  # jamais active à moitié
    assert failed.derniere_erreur and "RuntimeError" in failed.derniere_erreur
    assert failed.provisionnement_verrou_le is None  # verrou libéré malgré l'échec
    if step == "finalisation:commit":  # tout ou rien
        assert count(migrated, Utilisateur) == 0
        assert count(migrated, Appartenance) == 0

    result = prov.provision(failed.id, admin_email=ADMIN, admin_nom="Boss")  # reprise
    assert result.admin_temporary_password  # le mot de passe n'est jamais perdu par un échec
    done = company(migrated, "acme")
    assert (done.statut, done.etat_provisionnement, done.derniere_erreur) == ("active", "termine", None)
    if failed.identifiants_chiffres is not None:  # le mot de passe réservé est réutilisé
        assert done.identifiants_chiffres == failed.identifiants_chiffres
    assert count(migrated, Utilisateur) == 1
    assert count(migrated, Appartenance) == 1
    with Session(migrated) as s:
        n = s.scalar(select(func.count()).select_from(Role).where(Role.entreprise_id == done.id))
        assert n == 7
    assert strategy.roles["vorpal_acme"]
    assert "plateforme" in versions(strategy, "vorpal_acme")


@pytest.mark.parametrize("method", ["ensure_role", "ensure_database"])
def test_infrastructure_failure_then_resume_without_duplicates(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    method: str,
) -> None:
    prov = make(migrated, strategy, box, hasher)
    strategy.fail[method] = ConnectionError("serveur injoignable")
    with pytest.raises(ProvisioningError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert company(migrated, "acme").etat_provisionnement == "echec"
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert company(migrated, "acme").statut == "active"
    assert len(strategy.roles) == 1 and len(strategy.databases) == 1


def test_resume_keeps_the_same_role_password(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher, step_hook=Boom("base"))
    with pytest.raises(ProvisioningError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    first = strategy.roles["vorpal_acme"]  # rôle créé avant la panne
    prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss")
    assert strategy.roles["vorpal_acme"] == first


# -- deux entreprises sans collision ----------------------------------------------------------------
def test_two_companies_do_not_collide(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    a = prov.provision_new("alpha", "Alpha", admin_email="a@exemple.cd", admin_nom="A")
    b = prov.provision_new("beta", "Beta", admin_email="b@exemple.cd", admin_nom="B")
    assert a.nom_base != b.nom_base
    assert strategy.roles["vorpal_alpha"] != strategy.roles["vorpal_beta"]
    assert strategy.databases == {"vorpal_alpha", "vorpal_beta"}
    with pytest.raises(PermissionError):  # accès croisé refusé (doublure)
        strategy.connect("vorpal_beta", strategy.roles["vorpal_alpha"])
    with Session(migrated) as s:
        ids = {r.entreprise_id for r in s.scalars(select(Role)).all()}
        assert {a.entreprise_id, b.entreprise_id} <= ids
        assert count(migrated, Appartenance) == 2


def test_same_admin_for_two_companies(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    first = prov.provision_new("alpha", "Alpha", admin_email=ADMIN, admin_nom="Boss")
    second = prov.provision_new("beta", "Beta", admin_email=ADMIN, admin_nom="Boss")
    assert first.admin_temporary_password
    assert second.admin_temporary_password is None  # compte existant : mot de passe inchangé
    assert count(migrated, Utilisateur) == 1
    assert count(migrated, Appartenance) == 2


# -- modules ----------------------------------------------------------------------------------------
def test_requested_modules_only(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    result = make(migrated, strategy, box, hasher).provision_new(
        "acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=["ventes"]
    )
    assert result.modules == ("ventes",)
    seen = versions(strategy, "vorpal_acme")
    assert "ventes" in seen and "achats" not in seen


@pytest.mark.parametrize("modules", [["inconnu"], ["comptabilite_odoo"], ["ventes", "ventes"]])
def test_invalid_modules_rejected_without_side_effects(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    modules: list[str],
) -> None:
    prov = make(migrated, strategy, box, hasher)
    with pytest.raises(ValidationError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=modules)
    row = company(migrated, "acme")
    assert row.etat_provisionnement == "non_provisionnee"  # erreur de saisie : pas un « echec »
    assert row.provisionnement_verrou_le is None
    assert strategy.calls == []


def test_modules_cannot_change_after_reservation(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher, step_hook=Boom("role"))
    with pytest.raises(ProvisioningError):
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=["ventes"])
    row = company(migrated, "acme")
    with pytest.raises(ValidationError):
        prov.provision(row.id, admin_email=ADMIN, admin_nom="Boss", modules=["ventes", "stock"])


# -- saisie, statuts, verrou -------------------------------------------------------------------------
@pytest.mark.parametrize("slug", ["Acme", "a-b", "", "1abc", "x" * 57, "a b", 'a"b', "é"])
def test_invalid_slug(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService, slug: str
) -> None:
    with pytest.raises(ValidationError):
        make(migrated, strategy, box, hasher).register(slug, "Nom")
    assert count(migrated, Entreprise) == 0


def test_register_is_idempotent(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    assert prov.register("acme", "ACME") == prov.register("acme", "Autre nom")
    assert count(migrated, Entreprise) == 1
    assert company(migrated, "acme").nom_base is None  # en attente : AUCUNE base créée
    assert strategy.calls == []


def test_pending_company_has_no_database_until_provisioned(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    make(migrated, strategy, box, hasher).register("acme", "ACME")
    row = company(migrated, "acme")
    assert (row.statut, row.etat_provisionnement) == ("en_attente_validation", "non_provisionnee")
    assert strategy.databases == set()


def test_database_name_collision_is_a_conflict(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    a = prov.register("acme", "ACME")
    b = prov.register("autre", "Autre")
    with Session(migrated) as s:  # nom de base déjà réservé par une autre entreprise
        s.get(Entreprise, b).nom_base = "vorpal_acme"  # type: ignore[union-attr]
        s.commit()
    with pytest.raises(ConflictError):
        prov.provision(a, admin_email=ADMIN, admin_nom="Boss")
    assert strategy.calls == []
    assert company(migrated, "acme").etat_provisionnement == "non_provisionnee"


@pytest.mark.parametrize("statut", ["suspendue", "archivee"])
def test_suspended_or_archived_company_is_refused(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    statut: str,
) -> None:
    prov = make(migrated, strategy, box, hasher)
    cid = prov.register("acme", "ACME")
    with Session(migrated) as s:
        s.get(Entreprise, cid).statut = statut  # type: ignore[union-attr]
        s.commit()
    with pytest.raises(ValidationError):
        prov.provision(cid, admin_email=ADMIN, admin_nom="Boss")
    assert strategy.calls == []


def test_unknown_company(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    with pytest.raises(NotFoundError):
        make(migrated, strategy, box, hasher).provision(
            "inexistante", admin_email=ADMIN, admin_nom="Boss"
        )


def test_invalid_admin(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = make(migrated, strategy, box, hasher)
    cid = prov.register("acme", "ACME")
    with pytest.raises(ValidationError):
        prov.provision(cid, admin_email="pas-un-mail", admin_nom="Boss")
    with pytest.raises(ValidationError):
        prov.provision(cid, admin_email=ADMIN, admin_nom="  ")


def test_concurrent_provisioning_is_refused_then_stale_lock_expires(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    prov = make(migrated, strategy, box, hasher, clock=clock)
    cid = prov.register("acme", "ACME")
    with Session(migrated) as s:  # un autre processus détient le verrou
        s.get(Entreprise, cid).provisionnement_verrou_le = clock.now  # type: ignore[union-attr]
        s.commit()
    with pytest.raises(ProvisioningInProgressError):
        prov.provision(cid, admin_email=ADMIN, admin_nom="Boss")
    assert strategy.calls == []
    assert company(migrated, "acme").provisionnement_verrou_le is not None  # pas libéré par nous

    clock.advance(seconds=LOCK_TTL.total_seconds() + 60)  # verrou d'un processus mort : expiré
    assert prov.provision(cid, admin_email=ADMIN, admin_nom="Boss").admin_temporary_password
    assert company(migrated, "acme").provisionnement_verrou_le is None


# -- secrets ----------------------------------------------------------------------------------------
def test_no_password_leaks_in_logs_errors_or_state(
    migrated: Engine,
    strategy: SqliteFileStrategy,
    box: SecretBox,
    hasher: PasswordService,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    prov = make(migrated, strategy, box, hasher)
    cid = prov.register("acme", "ACME")

    class LeakyError(Exception):
        pass

    def leak(step: str) -> None:
        if step == "base":  # le rôle existe déjà : on connaît le mot de passe réservé
            raise LeakyError(f"échec avec {strategy.roles['vorpal_acme']}")

    prov._hook = leak
    with pytest.raises(ProvisioningError) as caught:
        prov.provision(cid, admin_email=ADMIN, admin_nom="Boss")
    secret = strategy.roles["vorpal_acme"]
    assert secret not in str(caught.value)
    assert secret not in caplog.text
    row = company(migrated, "acme")
    assert secret not in (row.derniere_erreur or "")
    assert "***" in (row.derniere_erreur or "")

    prov._hook = None
    result = prov.provision(cid, admin_email=ADMIN, admin_nom="Boss")
    assert secret not in caplog.text
    assert (result.admin_temporary_password or "") not in caplog.text


def test_tenant_schema_is_applied_once(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    make(migrated, strategy, box, hasher).provision_new(
        "acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=["ventes"]
    )
    eng = strategy.connect("vorpal_acme", strategy.roles["vorpal_acme"])
    try:
        tables = set(inspect(eng).get_table_names())
    finally:
        eng.dispose()
    assert {"plateforme_audit", "plateforme_audit_tete", "plateforme_evenements"} <= tables


def test_module_needing_arguments_requires_a_factory(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, catalog_with_factory_dgi())
    with pytest.raises(ProvisioningError) as caught:
        prov.provision_new("acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=["dgi"])
    assert isinstance(caught.value.__cause__, ProvisioningError)
    assert caught.value.__cause__.code == "module_factory_required"
    assert company(migrated, "acme").etat_provisionnement == "echec"


def test_custom_module_factory_is_used_in_order(
    migrated: Engine, strategy: SqliteFileStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    built: list[str] = []

    def factory(entry: Any, cls: Any) -> Any:
        built.append(entry.name)
        return default_module_factory(entry, cls)

    make(migrated, strategy, box, hasher, module_factory=factory).provision_new(
        "acme", "ACME", admin_email=ADMIN, admin_nom="Boss", modules=["stock", "ventes"]
    )
    assert built == ["ventes", "stock"]  # ordre du catalogue (aucune dépendance déclarée)
