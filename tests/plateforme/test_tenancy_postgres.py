"""C2 sur PostgreSQL réel : rôle et base dédiés, propriété des tables, accès croisés (R6).

Ignoré si ``VORPAL_TEST_DATABASE_URL`` est absente. Le rôle de cette URL doit pouvoir créer des rôles
et des bases (superutilisateur du compose de développement). Chaque test utilise des noms uniques
``vorpal_t<hex>`` et les supprime à la fin : rien ne reste dans le serveur de Josh.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.audit.persistent_audit import PersistentAuditLog
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.provisioner import ProvisioningError, TenantProvisioner
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

ADMIN = "boss@exemple.cd"


@pytest.fixture
def admin_url() -> str:
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    return url


@pytest.fixture
def strategy(admin_url: str) -> PostgresDedicatedStrategy:
    return PostgresDedicatedStrategy(admin_url)


@pytest.fixture
def new_name(strategy: PostgresDedicatedStrategy) -> Iterator[Callable[[], str]]:
    """Fabrique de noms uniques ; tout ce qui a été créé est supprimé à la fin."""
    created: list[str] = []

    def make() -> str:
        name = f"vorpal_t{uuid.uuid4().hex[:12]}"
        created.append(name)
        return name

    yield make
    for name in created:
        strategy.drop(name)


@pytest.fixture
def control(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    migrate.upgrade(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def provisioner(
    control: Engine, strategy: PostgresDedicatedStrategy, box: SecretBox
) -> TenantProvisioner:
    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    return TenantProvisioner(control, strategy, box, hasher, load_catalog())


def role_url(admin_url: str, name: str, password: str, database: str) -> URL:
    return make_url(admin_url).set(
        drivername="postgresql+psycopg", username=name, password=password, database=database
    )


def password_of(control: Engine, box: SecretBox, slug: str) -> str:
    with Session(control) as s:
        row = s.scalars(select(Entreprise).where(Entreprise.slug == slug)).one()
        return box.decrypt_text(row.identifiants_chiffres or "", f"entreprise:{row.id}:base")


def slug_of(name: str) -> str:
    return name.removeprefix("vorpal_")


# -- création complète, droits, propriété ---------------------------------------------------------
def test_full_provisioning_on_postgresql(
    admin_url: str,
    provisioner: TenantProvisioner,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_name: Callable[[], str],
) -> None:
    name = new_name()
    started = time.perf_counter()
    result = provisioner.provision_new(
        slug_of(name), "Entreprise test", admin_email=ADMIN, admin_nom="Boss"
    )
    elapsed = time.perf_counter() - started
    print(f"\n[C2] création complète sur PostgreSQL : {elapsed:.2f} s")
    assert elapsed < 60  # cible du cahier §6.2 (mesure sur ce poste, pas sur le VPS)
    assert result.nom_base == name

    with psycopg.connect(admin_url) as conn:
        flags = conn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolcanlogin, rolconnlimit, "
            "rolreplication, rolbypassrls FROM pg_roles WHERE rolname = %s",
            (name,),
        ).fetchone()
        assert flags == (False, False, False, True, 6, False, False)
        owner = conn.execute(
            "SELECT pg_catalog.pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (name,)
        ).fetchone()
        assert owner == (name,)
        public_grants = conn.execute(
            "SELECT count(*) FROM pg_database d, aclexplode(d.datacl) a "
            "WHERE d.datname = %s AND a.grantee = 0",
            (name,),
        ).fetchone()
        assert public_grants == (0,)  # PUBLIC n'a plus CONNECT

    engine = strategy.connect(name, password_of(control, box, slug_of(name)))
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_user")).scalar_one() == name
            owners = {
                r[0]
                for r in conn.execute(
                    text("SELECT tableowner FROM pg_tables WHERE schemaname = 'public'")
                )
            }
            assert owners == {name}  # le rôle de l'entreprise possède TOUTES ses tables
            tables = {
                r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
            }
            assert {"plateforme_audit", "vorpal_schema_versions"} <= tables
        audit = PersistentAuditLog(engine)  # G1 utilisable dans la base créée
        audit.record("u", "test.action", "entite", "1")
        assert audit.verify_chain() is True
    finally:
        engine.dispose()


def test_cross_company_access_is_denied(
    admin_url: str,
    provisioner: TenantProvisioner,
    control: Engine,
    box: SecretBox,
    new_name: Callable[[], str],
) -> None:
    a, b = new_name(), new_name()
    provisioner.provision_new(slug_of(a), "A", admin_email="a@exemple.cd", admin_nom="A")
    provisioner.provision_new(slug_of(b), "B", admin_email="b@exemple.cd", admin_nom="B")
    pa = password_of(control, box, slug_of(a))
    pb = password_of(control, box, slug_of(b))
    assert pa != pb
    for who, pwd, target in ((a, pa, b), (b, pb, a), (a, "mauvais-mot-de-passe", a)):
        engine = create_engine(role_url(admin_url, who, pwd, target))
        try:
            with pytest.raises(OperationalError), engine.connect():
                pass
        finally:
            engine.dispose()
    # contrôle positif : chacun entre chez lui
    engine = create_engine(role_url(admin_url, a, pa, a))
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()


def test_resume_after_failure_creates_one_role_and_one_database(
    admin_url: str,
    control: Engine,
    strategy: PostgresDedicatedStrategy,
    box: SecretBox,
    new_name: Callable[[], str],
) -> None:
    fired: list[str] = []

    def hook(step: str) -> None:
        if step == "schema" and not fired:
            fired.append(step)
            raise RuntimeError("panne simulée")

    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    prov = TenantProvisioner(control, strategy, box, hasher, load_catalog(), step_hook=hook)
    name = new_name()
    with pytest.raises(ProvisioningError, match="Échec du provisionnement"):
        prov.provision_new(slug_of(name), "Reprise", admin_email=ADMIN, admin_nom="Boss")
    prov.provision_new(slug_of(name), "Reprise", admin_email=ADMIN, admin_nom="Boss")
    with psycopg.connect(admin_url) as conn:
        roles = conn.execute("SELECT count(*) FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
        dbs = conn.execute("SELECT count(*) FROM pg_database WHERE datname = %s", (name,)).fetchone()
    assert roles == (1,) and dbs == (1,)
    with Session(control) as s:
        assert s.scalars(select(Entreprise)).one().statut == "active"


# -- stratégie seule ----------------------------------------------------------------------------------
def test_role_password_is_updated_and_special_characters_are_safe(
    admin_url: str, strategy: PostgresDedicatedStrategy, new_name: Callable[[], str]
) -> None:
    name = new_name()
    strategy.ensure_role(name, "premier")
    strategy.ensure_database(name, name)
    weird = "p'w\"d;--\\$1 é"
    strategy.ensure_role(name, weird)  # le rôle existe : ALTER, même état final
    strategy.ensure_database(name, name)  # idempotent
    old = create_engine(role_url(admin_url, name, "premier", name))
    try:
        with pytest.raises(OperationalError), old.connect():
            pass
    finally:
        old.dispose()
    engine = strategy.connect(name, weird)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_user")).scalar_one() == name
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "bad", ['x"; DROP ROLE vorpal; --', "Majuscule", "a-b", "", "x" * 64, "pg_admin", "postgres"]
)
def test_identifiers_are_validated_before_any_ddl(bad: str) -> None:
    offline = PostgresDedicatedStrategy("postgresql://u:p@127.0.0.1:1/x")  # aucune connexion ouverte
    with pytest.raises(ValidationError):
        offline.ensure_role(bad, "pwd")
    with pytest.raises(ValidationError):
        offline.ensure_database(bad, "vorpal_ok")
    with pytest.raises(ValidationError):
        offline.drop(bad)
    with pytest.raises(ValidationError):
        offline.connect(bad, "pwd")


def test_strategy_rejects_non_postgres_url_and_hides_password() -> None:
    with pytest.raises(ValidationError):
        PostgresDedicatedStrategy("sqlite:///x.db")
    strat = PostgresDedicatedStrategy("postgresql://admin:SECRETPWD@127.0.0.1:5432/postgres")
    assert "SECRETPWD" not in repr(strat)


def test_drop_is_idempotent(strategy: PostgresDedicatedStrategy, new_name: Callable[[], str]) -> None:
    name = new_name()
    strategy.drop(name)  # rien à supprimer : sans erreur
    strategy.ensure_role(name, "pwd")
    strategy.ensure_database(name, name)
    strategy.drop(name)
    strategy.drop(name)
