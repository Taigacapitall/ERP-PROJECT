"""C3 sur PostgreSQL réel : pool 4+2, rôle dédié, aucune fuite de connexion (R6, cahier §5.1).

Ignoré si ``VORPAL_TEST_DATABASE_URL`` est absente (même prérequis que ``test_tenancy_postgres.py``).
Chaque test crée des entreprises ``vorpal_t<hex>`` et les supprime à la fin.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from vorpal.core.events import Event
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.provisioner import ProvisionResult, TenantProvisioner
from vorpal.plateforme.tenancy.runtime import (
    RuntimeSettings,
    TenantRuntime,
    TenantUnavailableError,
)
from vorpal.plateforme.tenancy.strategy import PoolSettings, PostgresDedicatedStrategy

WAIT = 15.0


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
def new_slug(strategy: PostgresDedicatedStrategy) -> Iterator[Callable[[], str]]:
    created: list[str] = []

    def make() -> str:
        slug = f"t{uuid.uuid4().hex[:12]}"
        created.append(f"vorpal_{slug}")
        return slug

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


def provision(
    control: Engine,
    strategy: PostgresDedicatedStrategy,
    box: SecretBox,
    slug: str,
    modules: list[str] | None = None,
) -> ProvisionResult:
    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    prov = TenantProvisioner(control, strategy, box, hasher, load_catalog())
    return prov.provision_new(
        slug, slug, admin_email=f"{slug}@exemple.cd", admin_nom="Boss", modules=modules
    )


def runtime_for(
    control: Engine,
    strategy: PostgresDedicatedStrategy,
    box: SecretBox,
    settings: RuntimeSettings | None = None,
) -> TenantRuntime:
    settings = settings or RuntimeSettings(acquire_timeout=WAIT, close_wait=WAIT)
    return TenantRuntime(control, strategy, box, load_catalog(), settings=settings)


def connections(admin_url: str, *names: str) -> int:
    with psycopg.connect(admin_url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = ANY(%s)", (list(names),)
        ).fetchone()
    assert row is not None
    return int(row[0])


def wait_for_zero(admin_url: str, *names: str, timeout: float = 5.0) -> int:
    """Le serveur met un instant à retirer un backend dont le client s'est déconnecté."""
    deadline = time.monotonic() + timeout
    count = connections(admin_url, *names)
    while count and time.monotonic() < deadline:
        time.sleep(0.1)
        count = connections(admin_url, *names)
    return count


def test_company_opens_as_its_own_role_with_the_execution_pool(
    admin_url: str,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    slug = new_slug()
    made = provision(control, strategy, box, slug)
    started = time.perf_counter()
    with runtime_for(control, strategy, box) as runtime:
        with runtime.acquire(made.entreprise_id) as tenant:
            print(f"\n[C3] ouverture d'un contexte PostgreSQL : {time.perf_counter() - started:.2f} s")
            with tenant.engine.connect() as conn:
                assert conn.execute(text("SELECT current_user")).scalar_one() == made.nom_base
            assert tenant.engine.pool.size() == 4  # pool de 4 (+ 2 de débordement)
            assert set(tenant.module_states.values()) == {"RUNNING"}
            tenant.audit.record("u", "test.pg", "entite", "1")
            tenant.app.event_bus.publish(Event(type="test.pg", payload={"ok": True}))
            assert tenant.audit.verify_chain() is True
            assert len(tenant.events.list_events("test.pg")) == 1
    assert wait_for_zero(admin_url, made.nom_base) == 0


def test_pool_never_exceeds_the_role_limit_of_six(
    admin_url: str,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    made = provision(control, strategy, box, new_slug(), [])
    settings = RuntimeSettings(pool=PoolSettings(pool_timeout=0.5), acquire_timeout=WAIT)
    with runtime_for(control, strategy, box, settings) as runtime:
        with runtime.acquire(made.entreprise_id) as tenant:
            held = [tenant.engine.connect() for _ in range(6)]  # 4 + 2 : le maximum
            try:
                assert connections(admin_url, made.nom_base) == 6
                with pytest.raises(PoolTimeoutError):  # la 7e attend puis échoue : jamais de 7e
                    tenant.engine.connect()
                assert connections(admin_url, made.nom_base) == 6
            finally:
                for conn in held:
                    conn.close()


def test_eviction_and_shutdown_leave_no_connection_behind(
    admin_url: str,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    made = [provision(control, strategy, box, new_slug(), ["ventes"]) for _ in range(3)]
    names = [m.nom_base for m in made]
    settings = RuntimeSettings(max_contexts=2, max_total_connections=12, acquire_timeout=WAIT)
    runtime = runtime_for(control, strategy, box, settings)
    for m in made:  # 3 entreprises, 2 places : la première est évincée à la troisième ouverture
        with runtime.acquire(m.entreprise_id) as tenant:
            with tenant.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
    assert runtime.stats().live == 2
    assert wait_for_zero(admin_url, names[0]) == 0  # évincée : ses connexions sont rendues
    runtime.close()
    assert wait_for_zero(admin_url, *names) == 0  # arrêt : plus aucune connexion
    assert runtime.stats().live == 0


def test_replacing_a_context_never_exceeds_the_limit(
    admin_url: str,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    """Après ``invalidate`` d'un contexte utilisé, le nouveau n'ouvre ses connexions qu'après la
    fermeture de l'ancien (sinon 12 connexions pour un rôle limité à 6)."""
    made = provision(control, strategy, box, new_slug(), [])
    with runtime_for(control, strategy, box) as runtime:
        first = runtime.acquire(made.entreprise_id)
        with first.value.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        runtime.invalidate(made.entreprise_id)
        first.release()
        with runtime.acquire(made.entreprise_id) as tenant:
            with tenant.engine.connect() as conn:
                assert conn.execute(text("SELECT 1")).scalar_one() == 1
            assert connections(admin_url, made.nom_base) <= 6


def test_company_cannot_reach_another_companys_database(
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    alpha = provision(control, strategy, box, new_slug(), [])
    beta = provision(control, strategy, box, new_slug(), [])
    with runtime_for(control, strategy, box) as runtime, runtime.acquire(alpha.entreprise_id) as a:
        with a.engine.connect() as conn:
            can_connect = conn.execute(
                text("SELECT has_database_privilege(:db, 'CONNECT')"), {"db": beta.nom_base}
            ).scalar_one()
            assert can_connect is False  # R6 : isolation par rôle, vérifiée depuis le contexte


def test_suspended_company_is_refused_and_its_connections_released(
    admin_url: str,
    strategy: PostgresDedicatedStrategy,
    control: Engine,
    box: SecretBox,
    new_slug: Callable[[], str],
) -> None:
    made = provision(control, strategy, box, new_slug(), [])
    with runtime_for(control, strategy, box) as runtime:
        with runtime.acquire(made.entreprise_id) as tenant:
            with tenant.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        with Session(control) as s:
            s.execute(
                update(Entreprise)
                .where(Entreprise.id == made.entreprise_id)
                .values(statut="suspendue")
            )
            s.commit()
        runtime.invalidate(made.entreprise_id)  # ce que fera C6 à la suspension
        assert wait_for_zero(admin_url, made.nom_base) == 0
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(made.entreprise_id)
        assert caught.value.code == "company_suspended"
