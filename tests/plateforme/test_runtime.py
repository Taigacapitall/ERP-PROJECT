"""Tests de vorpal.plateforme.tenancy.runtime (brique C3), sur la vraie chaîne C2 + G1.

La base de contrôle tourne sur SQLite ET PostgreSQL (fixture ``migrated``) ; l'espace de chaque
entreprise est la doublure SQLite de C2 (``SqliteFileStrategy``). Le PostgreSQL réel (pool 4+2, fuite
de connexions, rôle dédié) est couvert par ``test_runtime_postgres.py`` ; la mécanique du cache (LRU,
bail, éviction, arrêt) par ``test_cache.py``.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from vorpal.core.errors import NotFoundError, ValidationError
from vorpal.core.events import Event
from vorpal.core.module import BaseModule
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.catalog import CatalogEntry, load_catalog
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.cache import CacheClosedError
from vorpal.plateforme.tenancy.provisioner import (
    ProvisionResult,
    TenantProvisioner,
    default_module_factory,
)
from vorpal.plateforme.tenancy.runtime import (
    RuntimeSettings,
    TenantRuntime,
    TenantUnavailableError,
    credentials_context,
)
from vorpal.plateforme.tenancy.strategy import PoolSettings

WAIT = 10.0


class RecordingStrategy(SqliteFileStrategy):
    """Doublure SQLite qui note les pools demandés et suit chaque moteur ouvert puis libéré."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.pools: list[PoolSettings] = []
        self.engines: list[Engine] = []
        self.disposed: list[Engine] = []
        self.refuse: Exception | None = None

    def open_pooled(self, name: str, password: str, pool: PoolSettings) -> Engine:
        self.calls.append(f"open_pooled:{name}")
        self.pools.append(pool)
        if self.refuse is not None:
            raise self.refuse
        if self.roles.get(name) != password:
            raise PermissionError("accès refusé")
        if name not in self.databases:
            raise RuntimeError("base absente")
        engine = create_engine(
            f"sqlite:///{self.directory / (name + '.db')}",
            connect_args={"check_same_thread": False},  # le contexte passe d'un fil à l'autre
        )
        event.listen(engine, "engine_disposed", lambda e: self.disposed.append(e))
        self.engines.append(engine)
        return engine

    def alive(self) -> int:
        return len(self.engines) - len(self.disposed)


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> RecordingStrategy:
    return RecordingStrategy(tmp_path)


def provision(
    control: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    slug: str,
    modules: list[str] | None = None,
) -> ProvisionResult:
    prov = TenantProvisioner(control, strategy, box, hasher, load_catalog())
    return prov.provision_new(
        slug, slug.upper(), admin_email=f"{slug}@exemple.cd", admin_nom="Boss", modules=modules
    )


def add_light_company(
    control: Engine, strategy: RecordingStrategy, box: SecretBox, slug: str
) -> str:
    """Entreprise active sans module ni administrateur (100 entreprises sans attendre C2 à chaque fois)."""
    name, password = f"vorpal_{slug}", secrets.token_urlsafe(16)
    strategy.ensure_role(name, password)
    strategy.ensure_database(name, name)
    engine = strategy.connect(name, password)
    try:
        apply_schema(engine)
    finally:
        engine.dispose()
    with Session(control) as s:
        company = Entreprise(
            slug=slug, nom=slug, statut="active", nom_base=name,
            etat_provisionnement="termine", modules_actifs=[],
        )  # fmt: skip
        s.add(company)
        s.flush()
        company.identifiants_chiffres = box.encrypt(password, credentials_context(company.id))
        s.commit()
        return company.id


def catalog_with_factory_dgi() -> list[CatalogEntry]:
    """Catalogue où ``dgi`` pointe la classe à client injecté (constructeur à arguments)."""
    return [
        replace(e, module_path="vorpal.modules.dgi.module", class_name="DgiModule") if e.name == "dgi" else e
        for e in load_catalog()
    ]


def make_runtime(
    control: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    clock: FakeClock,
    **kwargs: Any,
) -> TenantRuntime:
    kwargs.setdefault("settings", RuntimeSettings(acquire_timeout=WAIT, close_wait=WAIT))
    entries = kwargs.pop("entries", None) or load_catalog()
    return TenantRuntime(control, strategy, box, entries, clock=clock, **kwargs)


def set_company(control: Engine, entreprise_id: str, **values: Any) -> None:
    with Session(control) as s:
        s.execute(update(Entreprise).where(Entreprise.id == entreprise_id).values(**values))
        s.commit()


# -- ouverture d'un contexte complet ----------------------------------------------------------------
def test_open_a_provisioned_company_with_persistent_audit_and_events(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme")
    runtime = make_runtime(migrated, strategy, box, clock)
    with runtime.acquire(made.entreprise_id) as tenant:
        assert (tenant.slug, tenant.nom_base) == ("acme", made.nom_base)
        assert set(tenant.module_states) == set(made.modules)
        assert set(tenant.module_states.values()) == {"RUNNING"}
        assert tenant.skipped == {}
        assert tenant.module("ventes").healthcheck() is True
        assert tenant.app.audit is tenant.audit and tenant.app.db is tenant.engine
        assert tenant.app.authz.is_permission_declared("ventes.view")
        assert strategy.pools == [PoolSettings()]  # pool 4 + 2, pre_ping (cahier §5.1)
        tenant.audit.record("u1", "test.action", "entite", "1")
        tenant.app.event_bus.publish(Event(type="test.event", payload={"n": 1}))
        assert [e.payload for e in tenant.events.list_events("test.event")] == [{"n": 1}]
    runtime.close()
    assert strategy.alive() == 0

    # Audit et événements sont PERSISTANTS : un nouveau contexte les retrouve.
    again = make_runtime(migrated, strategy, box, clock)
    with again.acquire(made.entreprise_id) as tenant:
        assert tenant.audit.count() == 1 and tenant.audit.verify_chain() is True
        assert len(tenant.events.list_events("test.event")) == 1
    again.close()


def test_two_companies_share_nothing(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    alpha = provision(migrated, strategy, box, hasher, "alpha", ["ventes"])
    beta = provision(migrated, strategy, box, hasher, "beta", ["ventes"])
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with (
            runtime.acquire(alpha.entreprise_id) as a,
            runtime.acquire(beta.entreprise_id) as b,
        ):
            assert a.engine is not b.engine and a.engine.url.database != b.engine.url.database
            assert a.app.event_bus is not b.app.event_bus and a.app.authz is not b.app.authz
            assert a.module("ventes") is not b.module("ventes")
            a.audit.record("u", "action.alpha", "e", "1")
            a.app.event_bus.publish(Event(type="evt.alpha"))
            assert b.audit.count() == 0 and b.events.list_events() == []
            assert a.audit.count() == 1 and len(a.events.list_events("evt.alpha")) == 1
    assert strategy.alive() == 0


def test_runtime_uses_the_execution_pool_not_the_provisioning_connection(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    before = strategy.count("connect:")
    settings = RuntimeSettings(
        pool=PoolSettings(pool_size=3, max_overflow=1), max_contexts=4, max_total_connections=16
    )
    with make_runtime(migrated, strategy, box, clock, settings=settings) as runtime:
        runtime.acquire(made.entreprise_id).release()
    assert strategy.count("connect:") == before  # aucun connect() : réservé au provisionnement
    assert strategy.pools == [PoolSettings(pool_size=3, max_overflow=1)]


def test_credentials_context_is_the_one_used_by_the_provisioner(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, hasher: PasswordService
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, load_catalog())
    assert prov._context_label("abc") == credentials_context("abc") == "entreprise:abc:base"


# -- entreprises refusées ----------------------------------------------------------------------------
def test_unknown_company_is_not_found_and_blank_id_is_invalid(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, clock: FakeClock
) -> None:
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(NotFoundError) as caught:
            runtime.acquire("00000000-0000-0000-0000-000000000000")
        assert caught.value.code == "company_not_found"
        with pytest.raises(ValidationError):
            runtime.acquire("")


@pytest.mark.parametrize(
    ("values", "code"),
    [
        ({"statut": "suspendue"}, "company_suspended"),
        ({"statut": "archivee"}, "company_archived"),
        ({"statut": "en_attente_validation"}, "company_not_active"),
        ({"etat_provisionnement": "echec"}, "company_not_provisioned"),
        ({"identifiants_chiffres": None}, "company_not_provisioned"),
    ],
)
def test_company_that_cannot_be_served_is_never_opened(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
    values: dict[str, Any],
    code: str,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    set_company(migrated, made.entreprise_id, **values)
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(made.entreprise_id)
        assert caught.value.code == code
        assert runtime.stats().live == 0 and runtime.open_ids() == []
    assert strategy.engines == []  # aucune connexion ouverte pour une entreprise refusée


def test_pending_company_has_no_context(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, hasher: PasswordService, clock: FakeClock
) -> None:
    prov = TenantProvisioner(migrated, strategy, box, hasher, load_catalog())
    entreprise_id = prov.register("attente", "En attente")
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(entreprise_id)
        assert caught.value.code == "company_not_active"


def test_unreadable_credentials_are_reported_without_secret(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    other = box.encrypt("autre", "entreprise:ailleurs:base")  # chiffré pour un autre contexte
    set_company(migrated, made.entreprise_id, identifiants_chiffres=other)
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(made.entreprise_id)
    assert caught.value.code == "tenant_credentials_unreadable"
    assert strategy.engines == []


def test_unreachable_server_is_reported_and_leaves_nothing_open(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    strategy.refuse = ConnectionError("serveur injoignable")
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(made.entreprise_id)
        assert caught.value.code == "tenant_unreachable"
        assert runtime.stats().live == 0
        strategy.refuse = None
        runtime.acquire(made.entreprise_id).release()  # la panne n'empoisonne rien : reprise normale
    assert strategy.alive() == 0


def test_missing_platform_schema_is_reported_and_engine_is_released(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    (strategy.directory / f"{made.nom_base}.db").unlink()  # base vide : G1 jamais appliqué
    with make_runtime(migrated, strategy, box, clock) as runtime:
        with pytest.raises(TenantUnavailableError) as caught:
            runtime.acquire(made.entreprise_id)
        assert caught.value.code == "tenant_schema_missing"
        assert runtime.stats().live == 0
    assert len(strategy.engines) == 1 and strategy.alive() == 0  # moteur ouvert puis libéré


# -- modules ------------------------------------------------------------------------------------------
def test_only_activated_modules_are_started(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", ["ventes"])
    with make_runtime(migrated, strategy, box, clock) as runtime, runtime.acquire(
        made.entreprise_id
    ) as tenant:
        assert set(tenant.modules) == {"ventes"}
        assert tenant.app.authz.is_permission_declared("ventes.view")
        assert not tenant.app.authz.is_permission_declared("stock.view")
        with pytest.raises(NotFoundError) as caught:
            tenant.module("stock")  # non activé pour cette entreprise
        assert caught.value.code == "module_unavailable"


def test_module_problems_never_block_the_company(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", ["ventes"])
    set_company(
        migrated,
        made.entreprise_id,
        modules_actifs=["ventes", "inconnu", "comptabilite_odoo", "dgi"],
    )
    with make_runtime(
        migrated, strategy, box, clock, entries=catalog_with_factory_dgi()
    ) as runtime, runtime.acquire(made.entreprise_id) as tenant:
        assert set(tenant.module_states) == {"ventes"}
        assert set(tenant.skipped) == {"inconnu", "comptabilite_odoo", "dgi"}
        assert tenant.skipped["comptabilite_odoo"] == "archivé"  # jamais importé
        assert "fabrique" in tenant.skipped["dgi"]  # constructeur à arguments : fabrique requise
        assert tenant.module("ventes").healthcheck() is True


def test_module_factory_is_used_for_each_activated_module(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", ["ventes", "stock"])
    seen: list[str] = []

    def factory(entry: CatalogEntry, cls: type[BaseModule]) -> BaseModule:
        seen.append(entry.name)
        return default_module_factory(entry, cls)

    runtime = make_runtime(migrated, strategy, box, clock, module_factory=factory)
    with runtime.acquire(made.entreprise_id) as tenant:
        assert sorted(seen) == ["stock", "ventes"] and set(tenant.modules) == {"stock", "ventes"}
    runtime.close()


# -- statut, invalidation, inactivité ------------------------------------------------------------------
def test_suspension_takes_effect_on_an_already_open_context(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    settings = RuntimeSettings(status_check_interval=timedelta(seconds=30))
    runtime = make_runtime(migrated, strategy, box, clock, settings=settings)
    runtime.acquire(made.entreprise_id).release()
    set_company(migrated, made.entreprise_id, statut="suspendue")
    runtime.acquire(made.entreprise_id).release()  # intervalle de contrôle non écoulé
    clock.advance(seconds=31)
    with pytest.raises(TenantUnavailableError) as caught:
        runtime.acquire(made.entreprise_id)
    assert caught.value.code == "company_suspended"
    assert runtime.stats().live == 0 and strategy.alive() == 0  # contexte fermé, moteur libéré
    set_company(migrated, made.entreprise_id, statut="active")  # réactivation
    runtime.acquire(made.entreprise_id).release()
    runtime.close()


def test_invalidate_never_cuts_a_running_request(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    runtime = make_runtime(migrated, strategy, box, clock)
    with runtime.acquire(made.entreprise_id) as tenant:
        runtime.invalidate(made.entreprise_id)
        assert strategy.alive() == 1  # requête en cours : le moteur reste ouvert
        tenant.audit.record("u", "pendant.invalidation", "e", "1")  # et reste utilisable
    assert strategy.alive() == 0  # fermé dès le dernier bail rendu
    with runtime.acquire(made.entreprise_id) as fresh:
        assert fresh.audit.count() == 1  # nouveau contexte, mêmes données
    runtime.close()


def test_idle_context_is_closed_and_reopened_without_data_loss(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    settings = RuntimeSettings(idle_ttl=timedelta(minutes=5))
    runtime = make_runtime(migrated, strategy, box, clock, settings=settings)
    with runtime.acquire(made.entreprise_id) as tenant:
        tenant.audit.record("u", "avant", "e", "1")
    clock.advance(minutes=4)
    assert runtime.reap_idle() == 0
    clock.advance(minutes=2)
    assert runtime.reap_idle() == 1 and strategy.alive() == 0
    with runtime.acquire(made.entreprise_id) as tenant:
        assert tenant.audit.count() == 1
    assert len(strategy.engines) == 2
    runtime.close()


# -- bornes : 100 entreprises, concurrence, arrêt -----------------------------------------------------
def test_hundred_companies_with_bounded_memory_and_no_leak(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, clock: FakeClock
) -> None:
    ids = [add_light_company(migrated, strategy, box, f"e{i:03d}") for i in range(100)]
    settings = RuntimeSettings(max_contexts=5, max_total_connections=40, acquire_timeout=WAIT)
    runtime = make_runtime(migrated, strategy, box, clock, settings=settings)
    peak = 0
    for entreprise_id in ids:
        with runtime.acquire(entreprise_id) as tenant:
            tenant.audit.record("u", "visite", "e", entreprise_id)
            peak = max(peak, strategy.alive())
            assert runtime.stats().live <= 5
    peak = max(peak, strategy.alive())
    assert peak <= 5  # mémoire bornée : jamais plus de 5 moteurs ouverts
    assert len(strategy.engines) == 100
    assert runtime.settings.connection_bound == 30 <= 40  # plafond de connexions respecté
    runtime.close()
    assert strategy.alive() == 0 and runtime.stats().live == 0  # dispose() systématique
    assert runtime.stats().opened == runtime.stats().closed == 100


def test_concurrent_requests_share_one_context_per_company(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", ["ventes"])
    runtime = make_runtime(migrated, strategy, box, clock)
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            for _ in range(10):
                with runtime.acquire(made.entreprise_id) as tenant:
                    tenant.audit.record("u", "concurrent", "e", "1")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT * 6)
        assert not t.is_alive()
    assert errors == []
    assert len(strategy.engines) == 1  # une seule ouverture malgré 8 fils
    with runtime.acquire(made.entreprise_id) as tenant:
        assert tenant.audit.count() == 80 and tenant.audit.verify_chain() is True
    runtime.close()


def test_close_waits_for_running_requests_then_releases_everything(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", ["ventes"])
    runtime = make_runtime(migrated, strategy, box, clock)
    lease = runtime.acquire(made.entreprise_id)
    stopper = threading.Thread(target=runtime.close)
    stopper.start()
    time.sleep(0.3)
    assert stopper.is_alive() and strategy.alive() == 1  # attend la requête en cours
    with pytest.raises(CacheClosedError):
        runtime.acquire(made.entreprise_id)
    lease.value.audit.record("u", "derniere", "e", "1")  # elle peut finir son travail
    lease.release()
    stopper.join(WAIT)
    assert not stopper.is_alive()
    assert strategy.alive() == 0 and runtime.stats().live == 0
    runtime.close()  # idempotent


def test_context_manager_closes_the_runtime(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    hasher: PasswordService,
    clock: FakeClock,
) -> None:
    made = provision(migrated, strategy, box, hasher, "acme", [])
    with make_runtime(migrated, strategy, box, clock) as runtime:
        runtime.acquire(made.entreprise_id).release()
        assert strategy.alive() == 1
    assert strategy.alive() == 0


# -- réglages --------------------------------------------------------------------------------------------
def test_settings_respect_the_global_connection_ceiling() -> None:
    assert RuntimeSettings().connection_bound == 36  # 6 contextes x (4 + 2)
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings(max_contexts=7, max_total_connections=40)  # 42 > 40
    assert caught.value.code == "connection_ceiling"
    assert RuntimeSettings(max_contexts=7, max_total_connections=42).connection_bound == 42
    for bad in (
        {"max_contexts": 0},
        {"max_total_connections": 0},
        {"idle_ttl": timedelta(0)},
        {"status_check_interval": timedelta(seconds=-1)},
        {"acquire_timeout": -1.0},
        {"close_wait": -1.0},
    ):
        with pytest.raises(ValidationError):
            RuntimeSettings(**bad)


def test_settings_from_environment() -> None:
    assert RuntimeSettings.from_environ({}) == RuntimeSettings()
    settings = RuntimeSettings.from_environ(
        {
            "VORPAL_TENANT_MAX_CONTEXTS": "3",
            "VORPAL_TENANT_POOL_SIZE": "2",
            "VORPAL_TENANT_MAX_OVERFLOW": "1",
            "VORPAL_TENANT_MAX_CONNECTIONS": "20",
            "VORPAL_TENANT_IDLE_SECONDS": "60",
        }
    )
    assert settings.max_contexts == 3 and settings.max_total_connections == 20
    assert (settings.pool.pool_size, settings.pool.max_overflow) == (2, 1)
    assert settings.idle_ttl == timedelta(seconds=60)
    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.from_environ({"VORPAL_TENANT_MAX_CONTEXTS": "beaucoup"})
    assert caught.value.code == "invalid_setting"
    with pytest.raises(ValidationError):  # 40 contextes x 6 dépasse le plafond par défaut de 40
        RuntimeSettings.from_environ({"VORPAL_TENANT_MAX_CONTEXTS": "40"})


def test_pool_settings_validation() -> None:
    assert PoolSettings().max_connections == 6
    for bad in (
        {"pool_size": 0},
        {"max_overflow": -1},
        {"pool_timeout": 0},
        {"pool_recycle": 0},
    ):
        with pytest.raises(ValidationError):
            PoolSettings(**bad)

