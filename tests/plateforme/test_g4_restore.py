"""G4 : restauration vérifiée. PostgreSQL réel : VORPAL_TEST_DATABASE_URL, ``pg_dump``, ``pg_restore``."""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from scripts import g4_restore, g5_status
from tests.plateforme.conftest import FakeClock
from vorpal.plateforme.audit.persistent_audit import PersistentAuditLog
from vorpal.plateforme.backup import checks, pg
from vorpal.plateforme.backup.jobs import VERIFY_COMPANY, register_verification
from vorpal.plateforme.backup.restore import RestoreError, RestoreService
from vorpal.plateforme.backup.service import (
    BackupBusyError,
    BackupError,
    BackupService,
    Company,
)
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.backup.verification import failed_verifications
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Entreprise, JournalControle, Sauvegarde
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.provisioner import TenantProvisioner
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

MODULES = ["ventes", "comptabilite"]
PG_RESTORE = os.environ.get("VORPAL_PG_RESTORE", "pg_restore")
PG_DUMP = os.environ.get("VORPAL_PG_DUMP", "pg_dump")


@dataclass
class World:
    admin_url: str
    control: Engine
    key: str
    box: SecretBox
    backups: BackupService
    clock: FakeClock
    companies: list[Company]
    tmp: Path

    def service(self, **kwargs: Any) -> RestoreService:
        kwargs.setdefault("pg_restore", PG_RESTORE)
        return RestoreService(
            self.control, self.admin_url, self.box, self.backups,
            drain_seconds=0, clock=self.clock, **kwargs,
        )  # fmt: skip

    def sql(self, database: str, *statements: str) -> list[Any]:
        rows: list[Any] = []
        with pg.connect(self.backups._url, database) as conn:
            for statement in statements:
                cursor = conn.execute(statement)
                if cursor.description:
                    rows = cursor.fetchall()
        return rows

    def audit(self, company: Company, action: str) -> None:
        url = self.backups._url.set(drivername="postgresql+psycopg", database=company.database)
        engine = create_engine(url)
        try:
            PersistentAuditLog(engine).record(
                user="t", action=action, entity="x", entity_id="1", before=None, after=None
            )
        finally:
            engine.dispose()

    def marker(self, company: Company) -> list[str]:
        return [str(r[0]) for r in self.sql(company.database, "SELECT v FROM temoin ORDER BY 1")]

    def state(self, backup_id: str) -> str:
        with Session(self.control) as db:
            row = db.get(Sauvegarde, backup_id)
            assert row is not None
            return row.statut

    def maintenance(self, company: Company) -> bool:
        with Session(self.control) as db:
            return bool(db.scalar(select(Entreprise.maintenance).where(Entreprise.id == company.id)))

    def actions(self) -> list[str]:
        with Session(self.control) as db:
            return list(db.scalars(select(JournalControle.action).order_by(JournalControle.id)))

    def no_leftover(self) -> None:
        names = [str(r[0]) for r in self.sql("postgres", "SELECT datname FROM pg_database")]
        assert not [n for n in names if n.startswith("vbtmp_")]
        assert not list(Path(tempfile.gettempdir()).glob("vorpal-backup-*"))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    admin_url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    pg.tool_major(PG_DUMP)
    pg.tool_major(PG_RESTORE)  # absent : échec visible, jamais un test ignoré en silence
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))  # « aucun clair restant »
    strategy = PostgresDedicatedStrategy(admin_url)
    control = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    migrate.upgrade(control)
    key = generate_master_key("k1")
    box, clock = SecretBox(KeyRing.from_entries([key])), FakeClock()
    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    provisioner = TenantProvisioner(control, strategy, box, hasher, load_catalog())
    slugs = [f"t{uuid.uuid4().hex[:12]}" for _ in range(2)]
    try:
        for slug in slugs:
            provisioner.provision_new(
                slug, slug, admin_email=f"{slug}@exemple.cd", admin_nom="A", modules=MODULES
            )
        settings = BackupSettings(tmp_path / "local", None, PG_DUMP)
        backups = BackupService(control, admin_url, box, settings, clock=clock)
        companies = [backups.company(s) for s in slugs]
        world = World(admin_url, control, key, box, backups, clock, companies, tmp_path)
        for company in companies:
            world.sql(
                company.database,
                "CREATE TABLE temoin (v text)",
                f'ALTER TABLE temoin OWNER TO "{company.database}"',
                "INSERT INTO temoin VALUES ('avant')",
            )
            world.audit(company, "avant")
        yield world
    finally:
        admin = PostgresDedicatedStrategy(admin_url)
        with admin._admin() as conn:
            for slug in slugs:
                for (name,) in conn.execute(
                    "SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (f"vorpal_{slug}",)
                ).fetchall():
                    conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
                conn.execute(f'DROP ROLE IF EXISTS "vorpal_{slug}"')
        control.dispose()


def add_entry(world: World, company: Company, debit: int, credit: int) -> None:
    """Écriture injectée directement en base (contourne les contrôles du module)."""
    world.sql(
        company.database,
        "INSERT INTO compta_accounts (code, name, reconcilable, is_active) "
        "VALUES ('T1', 't', false, true)",
        "INSERT INTO compta_journals (code, name, kind, is_active) VALUES ('ZZ', 'z', 'od', true)",
        "INSERT INTO compta_entries (id, number, journal_code, entry_date, fiscal_year, source_ref, "
        "reference, label, currency, company_currency, exchange_rate, kind, posted_at) VALUES "
        "('E1', 'N1', 'ZZ', '2026-01-01', '2026', 's1', '', '', 'USD', 'USD', '1', 'od', 'x')",
        _line(1, debit, 0),
        _line(2, 0, credit),
    )


def _line(order: int, debit: int, credit: int) -> str:
    return (
        "INSERT INTO compta_entry_lines (entry_id, line_order, account_code, debit_minor, "
        f"credit_minor, tx_debit, tx_credit, label) VALUES ('E1', {order}, 'T1', {debit}, "
        f"{credit}, '0', '0', '')"
    )


def test_round_trip_verifies_without_touching_the_live_database(world: World) -> None:
    a = world.companies[0]
    add_entry(world, a, 500, 500)
    info = world.backups.backup(a)
    world.sql(a.database, "INSERT INTO temoin VALUES ('après')")
    report = world.service().verify(info.id)
    assert report.ok, report.failures()
    assert {c.name: c.status for c in report.checks}["équilibre débit-crédit"] == checks.OK
    assert world.state(info.id) == "verifiee" and "backup.verified" in world.actions()
    assert world.marker(a) == ["après", "avant"]
    world.no_leftover()


def test_switch_then_revert_leaves_the_other_company_alone(world: World) -> None:
    a, b = world.companies
    info = world.backups.backup(a)
    for company in (a, b):
        world.sql(company.database, "INSERT INTO temoin VALUES ('après')")
    live = create_engine(
        PostgresDedicatedStrategy(world.admin_url)._role_url(a.database, _password(world, a)),
        pool_pre_ping=True,
    )
    with live.connect() as conn:  # pool d'un « autre processus » ouvert avant la bascule
        conn.exec_driver_sql("SELECT 1")
    outcome = world.service().restore(info.id, a.slug)
    assert outcome.kept and outcome.database == a.database and not outcome.maintenance
    assert world.marker(a) == ["avant"] and world.marker(b) == ["après", "avant"]
    with live.connect() as conn:  # même nom, même rôle : le pool retombe sur la base restaurée
        assert conn.exec_driver_sql("SELECT count(*) FROM temoin").scalar() == 1
    live.dispose()
    assert not world.maintenance(a) and world.state(info.id) == "terminee"
    with pytest.raises(Exception, match="not currently accepting"):
        world.sql(outcome.kept, "SELECT 1")
    assert world.service().kept_databases(a.slug) == [outcome.kept]

    world.clock.advance(days=1)
    back = world.service().revert(a.slug, a.slug)
    assert world.marker(a) == ["après", "avant"] and back.kept and not world.maintenance(a)
    assert "restore.reverted" in world.actions()
    world.no_leftover()


def _password(world: World, company: Company) -> str:
    from vorpal.plateforme.tenancy.runtime import credentials_context

    with Session(world.control) as db:
        token = db.scalar(select(Entreprise.identifiants_chiffres).where(Entreprise.id == company.id))
    assert token
    return world.box.decrypt_text(token, credentials_context(company.id))


@pytest.mark.parametrize("damage", ["altered", "truncated", "key"])
def test_unreadable_backup_is_refused_and_creates_nothing(world: World, damage: str) -> None:
    a = world.companies[0]
    info = world.backups.backup(a)
    assert world.service().verify(info.id).ok
    path = world.backups.store.path(info.key)
    if damage == "altered":
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 1
        path.write_bytes(bytes(data))
    elif damage == "truncated":
        path.write_bytes(path.read_bytes()[:-9])
    else:
        world.backups._box = SecretBox(KeyRing.from_entries([generate_master_key("k1")]))
    steps: list[str] = []
    with pytest.raises(RestoreError):
        world.service(fault=steps.append).verify(info.id)
    with pytest.raises(BackupError):
        world.service(fault=steps.append).restore(info.id, a.slug)
    assert steps == []  # rien n'a été créé
    assert world.state(info.id) == "terminee" and world.marker(a) == ["avant"]
    with Session(world.control) as db:
        assert failed_verifications(db) == [a.slug]
    world.no_leftover()


def _break_audit(world: World, a: Company) -> None:
    world.sql(a.database, "SET session_replication_role = replica", "UPDATE plateforme_audit SET action = 'faux'")


def _unbalance(world: World, a: Company) -> None:
    add_entry(world, a, 500, 499)


def _drop_trigger(world: World, a: Company) -> None:
    world.sql(a.database, "DROP TRIGGER plateforme_audit_ajout_seul ON plateforme_audit")


def _wrong_owner(world: World, a: Company) -> None:
    world.sql(a.database, "ALTER TABLE temoin OWNER TO CURRENT_USER")


def _future_schema(world: World, a: Company) -> None:
    world.sql(a.database, "UPDATE vorpal_schema_versions SET version = 99 WHERE module_name = 'ventes'")


@pytest.mark.parametrize(
    ("damage", "control"),
    [
        (_break_audit, "chaîne d'audit"),
        (_unbalance, "équilibre débit-crédit"),
        (_drop_trigger, "audit en ajout seul"),
        (_wrong_owner, "propriété des objets"),
        (_future_schema, "versions de schéma"),
    ],
)
def test_corrupted_database_is_refused(world: World, damage: Any, control: str) -> None:
    a = world.companies[0]
    damage(world, a)
    info = world.backups.backup(a)
    report = world.service().verify(info.id)
    assert not report.ok and control in report.failures(), report.failures()
    with pytest.raises(RestoreError, match="rien n'a été basculé"):
        world.service().restore(info.id, a.slug)
    assert world.state(info.id) == "terminee" and not world.maintenance(a)
    assert "backup.verify_failed" in world.actions() and "restore.switching" not in world.actions()
    world.no_leftover()


@pytest.mark.parametrize("manifest_change", ["count", "missing"])
def test_counts_must_match(world: World, monkeypatch: pytest.MonkeyPatch, manifest_change: str) -> None:
    a = world.companies[0]
    real = pg.describe

    def lying(conn: Any) -> dict[str, Any]:
        facts = real(conn)
        if manifest_change == "count":
            facts["comptages"]["public.temoin"] = 7
        else:
            del facts["comptages"]
        return facts

    monkeypatch.setattr(pg, "describe", lying)
    info = world.backups.backup(a)
    monkeypatch.setattr(pg, "describe", real)
    if manifest_change == "count":
        report = world.service().verify(info.id)
        assert not report.ok and "public.temoin" in report.failures()
    else:
        with pytest.raises(RestoreError, match="sans comptages"):
            world.service().verify(info.id)
    assert world.state(info.id) == "terminee"
    world.no_leftover()


@pytest.mark.parametrize(
    "step",
    ["ouverture", "base_creee", "restauree", "controlee", "maintenance", "fermee", "renommage", "bascule"],
)
def test_failure_at_every_step_leaves_a_consistent_company(world: World, step: str) -> None:
    a = world.companies[0]
    info = world.backups.backup(a)
    world.sql(a.database, "INSERT INTO temoin VALUES ('après')")

    def fault(reached: str) -> None:
        if reached == step:
            raise OSError(28, "No space left on device")

    with pytest.raises(OSError, match="No space"):
        world.service(fault=fault).restore(info.id, a.slug)
    # Avant l'échange : ancienne base. Après : nouvelle. Jamais entre les deux.
    assert world.marker(a) == (["avant"] if step == "bascule" else ["après", "avant"])
    assert not world.maintenance(a)
    world.no_leftover()
    assert world.service().restore(info.id, a.slug).kept  # relançable
    assert world.marker(a) == ["avant"]


def test_killed_in_the_middle_is_repaired_by_resume(world: World) -> None:
    a = world.companies[0]
    with Session(world.control) as db:
        row = db.get(Entreprise, a.id)
        assert row is not None
        row.maintenance = True
        db.commit()
    leftover = f"vbtmp_{a.id.replace('-', '')}_deadbeef"
    world.sql("postgres", f'CREATE DATABASE "{leftover}"')
    world.sql("postgres", f'ALTER DATABASE "{a.database}" ALLOW_CONNECTIONS false')
    assert world.service().resume(a.slug) is False
    assert not world.maintenance(a) and world.marker(a) == ["avant"]
    world.no_leftover()


def test_lost_database_and_role_are_rebuilt(world: World) -> None:
    a = world.companies[0]
    info = world.backups.backup(a)
    PostgresDedicatedStrategy(world.admin_url).drop(a.database)  # serveur neuf
    outcome = world.service().restore(info.id, a.slug)
    assert outcome.kept is None and world.marker(a) == ["avant"]
    engine = PostgresDedicatedStrategy(world.admin_url).connect(a.database, _password(world, a))
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM temoin").scalar() == 1
    engine.dispose()


def test_older_schema_keeps_maintenance(world: World) -> None:
    a = world.companies[0]
    info = world.backups.backup(a)
    with Session(world.control) as db:  # module activé après la sauvegarde
        row = db.get(Entreprise, a.id)
        assert row is not None
        row.modules_actifs = [*MODULES, "stock"]
        db.commit()
    assert world.service().restore(info.id, a.slug).maintenance and world.maintenance(a)


def test_concurrent_command_and_wrong_confirmation(world: World) -> None:
    a, b = world.companies
    info = world.backups.backup(a)
    with pytest.raises(RestoreError, match="Confirmation"):
        world.service().restore(info.id, b.slug)
    with world.backups.lock(a.id):
        with pytest.raises(BackupBusyError):
            world.service().restore(info.id, a.slug)
        with pytest.raises(BackupBusyError):
            world.service().verify(info.id)
    assert world.state(info.id) == "terminee"
    with pytest.raises(RestoreError, match="aucune base précédente"):
        world.service().revert(a.slug, a.slug)


def test_command_line_scheduled_task_and_status(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    a = world.companies[0]
    info = world.backups.backup(a)
    world.backups.backup(world.companies[1])
    env = {
        "VORPAL_BACKUP_DIR": str(world.tmp / "local"),
        "VORPAL_BACKUP_ALLOW_NO_OFFSITE": "1",
        "VORPAL_PG_RESTORE": PG_RESTORE,
        "VORPAL_CONTROL_DATABASE_URL": str(world.control.url),
        "VORPAL_ADMIN_DATABASE_URL": world.admin_url,
        "VORPAL_MASTER_KEY": world.key,
    }
    assert g4_restore.main(["restaurer", info.id, "--dry-run"], env) == 0
    assert world.state(info.id) == "terminee"
    assert g4_restore.main(["verifier", "--toutes"], env) == 0
    assert g4_restore.main(["restaurer", info.id, "--confirmer", "faux"], env) == 1
    assert g4_restore.main(["restaurer", info.id, "--confirmer", a.slug, "--delai", "0"], env) == 0
    assert g4_restore.main(["bases", a.slug], env) == 0
    assert g4_restore.main(["revenir", a.slug, "--confirmer", a.slug, "--delai", "0"], env) == 0
    assert g4_restore.main(["reprendre", a.slug], env) == 0
    assert g4_restore.main(["bases", a.slug], {}) == 2
    output = "".join(capsys.readouterr())
    assert world.admin_url not in output and "CONFORME" in output

    queue = TaskQueue(world.control, clock=world.clock)
    task = queue.enqueue(VERIFY_COMPANY, entreprise_id=a.id).task
    registry = HandlerRegistry()
    register_verification(registry, env, world.admin_url, world.box)
    handler = registry.get(VERIFY_COMPANY)
    assert handler is not None
    ctx = JobContext(task=task, control=world.control, clock=world.clock)
    with Session(world.control) as db:  # la ligne de commande a daté avec l'horloge réelle
        saved = db.get(Sauvegarde, info.id)
        assert saved is not None
        saved.verifiee_le = world.clock.now
        db.commit()
    assert handler(ctx) == {"verifications": 0}  # vérifiée il y a moins de 7 jours
    world.clock.advance(days=8)
    assert handler(ctx) == {"verifications": 1}
    assert world.service().verify_due(a.id, timedelta(days=7)) is None
    assert g5_status.collect(str(world.control.url), None, str(world.tmp))["restaurations"] == "ok"
    world.no_leftover()


def test_container_settings_reach_the_pg_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sans elles, le client du conteneur viserait en silence la base de docker compose."""
    tool = tmp_path / "pg_dump"
    tool.write_text('#!/bin/sh\necho "$VORPAL_PG_CONTAINER:$VORPAL_PG_CONTAINER_PORT"\n')
    tool.chmod(0o755)
    monkeypatch.setenv("VORPAL_PG_CONTAINER", "essai")
    monkeypatch.setenv("VORPAL_PG_CONTAINER_PORT", "55439")
    url = create_engine("postgresql+psycopg://u:p@127.0.0.1:55439/x").url
    assert b"".join(pg.dump(str(tool), url, "x", "s", 10)) == b"essai:55439\n"
