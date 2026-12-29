"""C4 : migrations multi-entreprises (maintenance, suivi, reprise, verrou, API, worker).

Les bases d'entreprise sont des fichiers SQLite (``SqliteFileStrategy``) ; la base de contrôle est SQLite
ET PostgreSQL (fixture ``engine``) : sur PostgreSQL le verrou testé est le vrai verrou consultatif. Le
dernier test utilise de vraies bases et de vrais rôles PostgreSQL.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, inspect, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme import api_world
from tests.plateforme.conftest import FakeClock
from tests.plateforme.g2_helpers import make_queue
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from tests.plateforme.test_runtime import catalog_with_factory_dgi
from vorpal.core.db import SchemaMigrationManager
from vorpal.modules.ventes.adapters.persistence.migrations import (
    create_schema_v1,
    downgrade_sync_columns_v2,
    downgrade_sync_columns_v3,
)
from vorpal.modules.ventes.module import VentesModule
from vorpal.plateforme.audit.changes import tracked_types
from vorpal.plateforme.audit.schema import TENANT_MIGRATIONS, apply_schema
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import (
    Entreprise,
    JournalControle,
    MigrationEntreprise,
)
from vorpal.plateforme.control.models import Session as SessionRow
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.settings import JobsSettings
from vorpal.plateforme.tenancy.maintenance import set_maintenance
from vorpal.plateforme.tenancy.migrator import (
    MigratorError,
    TenantMigrator,
    exit_code,
    main,
    read_versions,
    tenant_lock,
)
from vorpal.plateforme.tenancy.provisioner import TenantProvisioner
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy, TenantStrategy

MODULES = ["ventes", "comptabilite"]
ROOT = Path(__file__).resolve().parents[2]


class Strategy(SqliteFileStrategy):
    """Compte les moteurs encore ouverts."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.alive = 0

    def connect(self, name: str, password: str) -> Engine:
        engine = super().connect(name, password)
        self.alive += 1

        def closed(_engine: Engine) -> None:
            self.alive -= 1

        event.listen(engine, "engine_disposed", closed)
        return engine


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> Strategy:
    return Strategy(tmp_path)


def provision(
    control: Engine, strategy: TenantStrategy, box: SecretBox, slug: str, modules: list[str] | None = None
) -> str:
    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    provisioner = TenantProvisioner(control, strategy, box, hasher, load_catalog())
    return provisioner.provision_new(
        slug, slug, admin_email=f"{slug}@exemple.cd", admin_nom="Boss",
        modules=MODULES if modules is None else modules,
    ).entreprise_id  # fmt: skip


def make(control: Engine, strategy: TenantStrategy, box: SecretBox, **kwargs: Any) -> TenantMigrator:
    kwargs.setdefault("sleep", lambda _s: None)
    return TenantMigrator(control, strategy, box, load_catalog(), **kwargs)


def company(control: Engine, entreprise_id: str) -> Entreprise:
    with Session(control) as db:
        found = db.get(Entreprise, entreprise_id)
        assert found is not None
        return found


def rows(control: Engine, entreprise_id: str) -> list[MigrationEntreprise]:
    with Session(control) as db:
        stmt = select(MigrationEntreprise).where(MigrationEntreprise.entreprise_id == entreprise_id)
        return list(db.scalars(stmt.order_by(MigrationEntreprise.debut_le)))


def tenant_db(strategy: SqliteFileStrategy, slug: str) -> Engine:
    name = f"vorpal_{slug}"
    return strategy.connect(name, strategy.roles[name])


def set_company(control: Engine, entreprise_id: str, **values: Any) -> None:
    with Session(control) as db:
        db.execute(update(Entreprise).where(Entreprise.id == entreprise_id).values(**values))
        db.commit()


def break_install(monkeypatch: pytest.MonkeyPatch, database: str, message: str = "panne") -> None:
    """L'installation de Ventes échoue pour une seule base."""
    original = VentesModule.install

    def install(self: VentesModule, ctx: Any) -> None:
        if database in str(ctx.db.url):
            raise RuntimeError(message)
        original(self, ctx)

    monkeypatch.setattr(VentesModule, "install", install)


# -- mise à jour et traçabilité -----------------------------------------------------------------------
def test_up_to_date_company_is_unchanged_and_exactly_tracked(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme")
    before = company(migrated, acme)
    for _ in range(2):
        [result] = make(migrated, strategy, box).migrate()
        assert (result.outcome, result.maintenance) == ("inchangee", False)
    found = rows(migrated, acme)
    assert [r.module for r in found] == ["plateforme", "ventes", "comptabilite", "suivi_changements"] * 2
    assert {r.statut for r in found} == {"inchangee"}
    assert [(r.version_avant, r.version_apres) for r in found[:3]] == [(4, 4), (3, 3), (1, 1)]
    assert all(r.fin_le is not None and r.erreur is None for r in found)
    assert len({r.execution_id for r in found}) == 2
    after = company(migrated, acme)
    assert (after.maintenance, after.version, after.modifie_le) == (False, before.version, before.modifie_le)
    assert strategy.alive == 0


def test_old_database_is_migrated_without_loss(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme", modules=["ventes"])
    name = "vorpal_acme"
    (strategy.directory / f"{name}.db").unlink()  # base remplacée par une base d'avant D7 et D3
    engine = tenant_db(strategy, "acme")
    SchemaMigrationManager(engine).apply("plateforme", {1: TENANT_MIGRATIONS[1]})
    create_schema_v1(engine)
    downgrade_sync_columns_v3(engine)
    downgrade_sync_columns_v2(engine)
    SchemaMigrationManager(engine).apply("ventes", {1: lambda _e: None})
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ventes_customers (id, name, contacts_json, payment_terms_days, "
                "payment_terms_label, preferred_currency, is_active) "
                "VALUES ('c1', 'Ancien client', '[]', 30, 'Net 30', 'USD', 1)"
            )
        )
    engine.dispose()

    [result] = make(migrated, strategy, box).migrate()

    assert result.outcome == "migree", result.line()
    versions = {r.module: (r.version_avant, r.version_apres) for r in rows(migrated, acme)}
    assert versions["plateforme"] == (1, 4)
    assert versions["ventes"] == (1, 3)
    engine = tenant_db(strategy, "acme")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, name, version FROM ventes_customers")).all() == [
            ("c1", "Ancien client", 1)
        ]
    assert "customer" in tracked_types(engine)
    engine.dispose()
    [again] = make(migrated, strategy, box).migrate()
    assert again.outcome == "inchangee", again.line()


def test_replay_after_a_cut_between_platform_step_and_its_version(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    provision(migrated, strategy, box, "acme", modules=[])
    engine = tenant_db(strategy, "acme")
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM vorpal_schema_versions WHERE module_name = 'plateforme'"))
    with pytest.raises(Exception, match="plateforme_audit_tete"):
        apply_schema(engine)  # le piège : l'étape 1 n'est pas rejouable
    [result] = make(migrated, strategy, box).migrate()
    assert result.outcome == "migree", result.line()
    assert read_versions(engine)["plateforme"] == 4
    engine.dispose()


def test_partial_failure_keeps_maintenance_then_resumes(
    migrated: Engine, strategy: Strategy, box: SecretBox, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = {slug: provision(migrated, strategy, box, slug) for slug in ("acme", "beta", "cora")}
    break_install(monkeypatch, "vorpal_beta")

    results = make(migrated, strategy, box).migrate()

    assert [(r.slug, r.outcome) for r in results] == [
        ("acme", "inchangee"), ("beta", "echouee"), ("cora", "inchangee")
    ]  # fmt: skip
    assert exit_code(results) == 1
    assert [company(migrated, i).maintenance for i in ids.values()] == [False, True, False]
    failed = rows(migrated, ids["beta"])
    assert [(r.module, r.statut) for r in failed] == [("plateforme", "inchangee"), ("ventes", "echouee")]
    assert "panne" in (failed[-1].erreur or "")
    assert strategy.alive == 0

    monkeypatch.undo()
    results = make(migrated, strategy, box).migrate(["beta"])
    assert [r.outcome for r in results] == ["inchangee"]
    assert company(migrated, ids["beta"]).maintenance is False
    assert exit_code(results) == 0


def test_preflight_failure_does_not_set_maintenance(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme")
    other_key = SecretBox(KeyRing.from_entries([generate_master_key("k2")]))
    [result] = make(migrated, strategy, other_key).migrate()
    assert result.outcome == "echouee" and "contrôle préalable" in result.detail
    assert company(migrated, acme).maintenance is False
    assert [(r.module, r.statut) for r in rows(migrated, acme)] == [("*", "echouee")]


def test_maintenance_is_on_during_the_delay(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme")
    seen: list[tuple[float, bool]] = []
    make(
        migrated, strategy, box, drain_seconds=7,
        sleep=lambda s: seen.append((s, company(migrated, acme).maintenance)),
    ).migrate()  # fmt: skip
    assert seen == [(7, True)]


def test_interrupted_run_is_closed_and_resumed(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme")

    def killed(_seconds: float) -> None:
        with Session(migrated) as db:
            db.add(MigrationEntreprise(
                execution_id=str(uuid.uuid4()), entreprise_id=acme, module="ventes", statut="en_cours"
            ))  # fmt: skip
            db.commit()
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        make(migrated, strategy, box, sleep=killed).migrate()
    assert company(migrated, acme).maintenance is True and strategy.alive == 0

    [result] = make(migrated, strategy, box).migrate()
    assert result.outcome == "inchangee" and company(migrated, acme).maintenance is False
    statuses = [r.statut for r in rows(migrated, acme)]
    assert "en_cours" not in statuses and statuses.count("echouee") == 1


def test_who_is_migrated(migrated: Engine, strategy: Strategy, box: SecretBox) -> None:
    suspended = provision(migrated, strategy, box, "suspendue")
    archived = provision(migrated, strategy, box, "archivee")
    set_company(migrated, suspended, statut="suspendue")
    set_company(migrated, archived, statut="archivee")
    with Session(migrated) as db:
        db.add(Entreprise(slug="inachevee", nom="x", etat_provisionnement="echec"))
        db.commit()
    results = make(migrated, strategy, box).migrate()
    assert {r.slug: r.outcome for r in results} == {
        "archivee": "ignoree", "inachevee": "ignoree", "suspendue": "inchangee"
    }  # fmt: skip
    assert exit_code(results) == 0
    assert [(r.statut, r.erreur) for r in rows(migrated, archived)] == [("ignoree", "entreprise archivée")]
    [unknown] = make(migrated, strategy, box).migrate(["nulle_part"])
    assert unknown.outcome == "echouee" and exit_code([unknown]) == 1


def test_uninstallable_module_is_never_a_success(
    migrated: Engine, strategy: Strategy, box: SecretBox
) -> None:
    acme = provision(migrated, strategy, box, "acme")
    set_company(migrated, acme, modules_actifs=["ventes", "dgi"])  # DgiModule exige une fabrique
    [result] = TenantMigrator(migrated, strategy, box, catalog_with_factory_dgi()).migrate()
    assert result.outcome == "echouee" and "non installable" in result.detail
    assert company(migrated, acme).maintenance is True
    by_module = {r.module: r.statut for r in rows(migrated, acme)}
    assert by_module["dgi"] == "echouee" and by_module["ventes"] == "inchangee"


def test_no_secret_in_report_table_or_logs(
    migrated: Engine,
    strategy: Strategy,
    box: SecretBox,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    acme = provision(migrated, strategy, box, "acme")
    token = company(migrated, acme).identifiants_chiffres
    assert token is not None
    password = box.decrypt_text(token, credentials_context(acme))
    break_install(
        monkeypatch, "vorpal_acme",
        f"postgresql://u:{password}@h/db mot {password} [SQL: INSERT] [parameters: ('confidentiel',)]",
    )  # fmt: skip
    results = make(migrated, strategy, box).migrate()
    everything = " ".join(
        [r.line() + r.detail + str(r.modules) for r in results]
        + [r.erreur or "" for r in rows(migrated, acme)]
        + [caplog.text]
    )
    assert password not in everything and "confidentiel" not in everything


# -- verrou --------------------------------------------------------------------------------------------
def test_concurrent_run_is_refused(migrated: Engine, strategy: Strategy, box: SecretBox) -> None:
    acme = provision(migrated, strategy, box, "acme")
    inside, release = threading.Event(), threading.Event()

    def wait(_seconds: float) -> None:
        inside.set()
        assert release.wait(20)

    first: list[Any] = []
    thread = threading.Thread(
        target=lambda: first.extend(make(migrated, strategy, box, sleep=wait).migrate())
    )
    thread.start()
    try:
        assert inside.wait(20)
        [second] = make(migrated, strategy, box).migrate()
        assert second.outcome == "verrouillee" and exit_code([second]) == 1
        with pytest.raises(MigratorError) as refused:
            make(migrated, strategy, box).maintenance_off("acme")
        assert refused.value.code == "migration_in_progress"
    finally:
        release.set()
        thread.join(20)
    assert [r.outcome for r in first] == ["inchangee"]
    assert len({r.execution_id for r in rows(migrated, acme)}) == 1


_HOLDER = """
import sys
from sqlalchemy import create_engine
from vorpal.plateforme.tenancy.migrator import tenant_lock
with tenant_lock(create_engine(sys.argv[1]), sys.argv[2]) as got:
    print("pris" if got else "refuse", flush=True)
    sys.stdin.readline()
"""


def test_lock_covers_two_processes_and_dies_with_its_owner(migrated: Engine) -> None:
    url = migrated.url.render_as_string(hide_password=False)
    key = str(uuid.uuid4())
    holder = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, url, key],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=ROOT,
    )  # fmt: skip
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "pris"
        with tenant_lock(migrated, key) as got:
            assert got is False
        with tenant_lock(migrated, str(uuid.uuid4())) as other:
            assert other is True  # un verrou PAR entreprise
        holder.kill()  # aucune libération volontaire
        holder.wait(20)
        for _ in range(100):
            with tenant_lock(migrated, key) as got:
                if got:
                    break
            threading.Event().wait(0.1)
        assert got is True
    finally:
        holder.kill()
        holder.wait(20)


# -- status, maintenance off, base de contrôle ----------------------------------------------------------
def test_status_writes_nothing(migrated: Engine, strategy: Strategy, box: SecretBox) -> None:
    acme = provision(migrated, strategy, box, "acme")
    bare = provision(migrated, strategy, box, "nue", modules=[])
    (strategy.directory / "vorpal_nue.db").write_bytes(b"")  # base sans table de versions
    set_maintenance(migrated, acme, True)

    def snapshot() -> tuple[Any, ...]:
        with migrated.connect() as conn:
            control = [
                conn.execute(text(f"SELECT * FROM {t} ORDER BY 1")).all()
                for t in ("entreprises", "tenant_migrations", "journal_controle")
            ]
        files = [
            hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(strategy.directory.glob("vorpal_*.db"))
        ]
        return (control, files)

    before = snapshot()
    states = {s.slug: s for s in make(migrated, strategy, box).status()}
    assert snapshot() == before
    assert states["acme"].maintenance is True and states["nue"].versions == {}
    assert states["acme"].versions == {"plateforme": 4, "ventes": 3, "comptabilite": 1}
    assert states["acme"].derniere_execution == {} and company(migrated, bare).maintenance is False
    assert strategy.alive == 0


def test_maintenance_off(migrated: Engine, strategy: Strategy, box: SecretBox) -> None:
    acme = provision(migrated, strategy, box, "acme")
    set_maintenance(migrated, acme, True)
    assert make(migrated, strategy, box).maintenance_off("acme") is True
    assert make(migrated, strategy, box).maintenance_off("acme") is False
    assert company(migrated, acme).maintenance is False
    with Session(migrated) as db:
        actions = [a for a in db.scalars(select(JournalControle.action))]
    assert actions.count("tenancy.maintenance.off") == 1
    with pytest.raises(MigratorError):
        make(migrated, strategy, box).maintenance_off("nulle_part")


def test_outdated_control_database_is_refused(
    engine: Engine, strategy: Strategy, box: SecretBox
) -> None:
    migrate.upgrade(engine, "0006")
    for call in (make(engine, strategy, box).migrate, make(engine, strategy, box).status):
        with pytest.raises(MigratorError) as refused:
            call()
        assert refused.value.code == "control_outdated"
    assert "tenant_migrations" not in inspect(engine).get_table_names()


def test_control_migration_up_and_down_keeps_data(engine: Engine) -> None:
    migrate.upgrade(engine, "0006")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO entreprises (id, slug, nom) VALUES ('e1', 'ancienne', 'A')"))
    migrate.upgrade(engine, "0007")
    with engine.connect() as conn:
        assert not conn.execute(text("SELECT maintenance FROM entreprises")).scalar_one()
    migrate.downgrade(engine, "0006")
    assert "tenant_migrations" not in inspect(engine).get_table_names()
    assert "maintenance" not in {c["name"] for c in inspect(engine).get_columns("entreprises")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT slug FROM entreprises")).scalar_one() == "ancienne"
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0011"


def test_cli_requires_a_confirmed_backup(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VORPAL_CONTROL_DATABASE_URL", raising=False)
    assert main(["migrate-tenants"]) == 2
    assert "--sauvegarde-confirmee" in capsys.readouterr().err
    assert main(["maintenance", "off"]) == 2


# -- API et worker -----------------------------------------------------------------------------------
# Les fixtures du monde d'essai de D2 (deux entreprises, vraies gardes).
world = api_world.world


def test_api_answers_503_then_comes_back(world: api_world.World, migrated: Engine) -> None:
    app = api_world.build_app(world)
    admin, other = api_world.new_client(app), api_world.new_client(app)
    csrf = api_world.login_ok(admin, api_world.ADMIN_A)
    api_world.login_ok(other, api_world.ADMIN_B)
    url = f"/api/v1/notes/{api_world.NOTE_A}"
    assert admin.get(url).status_code == 200

    set_maintenance(migrated, world.company_a, True)
    refused = admin.get(url)
    assert (refused.status_code, refused.json()["code"]) == (503, "maintenance")
    assert refused.headers["Retry-After"] == "60"
    assert world.company_a not in world.runtime.open_ids()  # connexions rendues à la migration
    write = admin.post("/api/v1/notes", json={"texte": "x"}, headers=api_world.csrf_headers(csrf))
    assert write.status_code == 503
    assert other.get(f"/api/v1/notes/{api_world.NOTE_B}").status_code == 200
    with Session(migrated) as db:
        assert all(s.revoque_le is None for s in db.scalars(select(SessionRow)))

    set_maintenance(migrated, world.company_a, False)
    assert admin.get(url).status_code == 200  # même session


def test_worker_postpones_tasks_of_a_company_in_maintenance(
    migrated: Engine, strategy: Strategy, box: SecretBox, clock: FakeClock
) -> None:
    acme = provision(migrated, strategy, box, "acme", modules=[])
    beta = provision(migrated, strategy, box, "beta", modules=[])
    set_maintenance(migrated, acme, True)
    queue = make_queue(migrated, clock)
    ran: list[str | None] = []

    def handler(ctx: JobContext) -> None:
        ran.append(ctx.task.entreprise_id)

    registry = HandlerRegistry()
    registry.register("essai", handler)
    waiting = queue.enqueue("essai", entreprise_id=acme).task.id
    clock.advance(seconds=1)
    queue.enqueue("essai", entreprise_id=beta)
    worker = Worker(
        control=migrated, queue=queue, registry=registry, tenants=None,
        settings=JobsSettings(), clock=clock,
    )  # fmt: skip

    assert worker.run(until_idle=True) == 1
    assert ran == [beta]
    held = queue.get(waiting)
    assert held is not None and (held.statut, held.tentatives) == ("en_attente", 0)

    set_maintenance(migrated, acme, False)
    clock.advance(seconds=61)
    assert worker.run(until_idle=True) == 1
    assert ran == [beta, acme]


# -- PostgreSQL réel : bases, rôles dédiés, ligne de commande ---------------------------------------------
@pytest.fixture
def admin_url() -> str:
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    return url


@pytest.fixture
def slugs(admin_url: str) -> Iterator[Callable[[], str]]:
    created: list[str] = []

    def new() -> str:
        slug = f"c4{uuid.uuid4().hex[:12]}"
        created.append(f"vorpal_{slug}")
        return slug

    yield new
    for name in created:
        PostgresDedicatedStrategy(admin_url).drop(name)


def test_postgres_tenants_through_the_command_line(
    admin_url: str,
    slugs: Callable[[], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    key = generate_master_key("k1")
    box = SecretBox(KeyRing.from_entries([key]))
    url = f"sqlite:///{tmp_path / 'control.db'}"
    control = create_engine(url)
    migrate.upgrade(control)
    slug = slugs()
    acme = provision(control, PostgresDedicatedStrategy(admin_url), box, slug)
    monkeypatch.setenv("VORPAL_MASTER_KEY", key)
    common = ["--control-url", url, "--admin-url", admin_url, "--tenant", slug, "--json"]

    assert main(["migrate-tenants", "--sauvegarde-confirmee", "--delai", "0", *common]) == 0
    [report] = json.loads(capsys.readouterr().out)
    assert (report["outcome"], report["maintenance"]) == ("inchangee", False)
    assert main(["status", *common]) == 0
    [state] = json.loads(capsys.readouterr().out)
    assert state["versions"] == {"plateforme": 4, "ventes": 3, "comptabilite": 1}
    assert {r.statut for r in rows(control, acme)} == {"inchangee"}
    control.dispose()
