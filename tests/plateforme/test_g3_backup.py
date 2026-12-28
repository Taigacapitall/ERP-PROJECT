"""G3 : sauvegardes. Les tests PostgreSQL exigent VORPAL_TEST_DATABASE_URL et ``pg_dump``."""

from __future__ import annotations

import io
import os
import subprocess
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from scripts import g3_backup, g5_status
from tests.plateforme.conftest import FakeClock
from vorpal.core.errors import ValidationError
from vorpal.plateforme.backup import pg
from vorpal.plateforme.backup.crypto import BackupFileError, read_encrypted, write_encrypted
from vorpal.plateforme.backup.jobs import BACKUP_COMPANY, backup_schedules, register_backup
from vorpal.plateforme.backup.policy import Policy, kept, stale_companies
from vorpal.plateforme.backup.service import (
    OFFSITE_MARKER,
    BackupBusyError,
    BackupError,
    BackupService,
)
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.backup.store import DirectoryStore
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Entreprise, JournalControle, Sauvegarde
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext, TaskError
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.tenancy.provisioner import TenantProvisioner
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy


def new_box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


def sealed(box: SecretBox, payload: bytes, context: str = "c") -> bytes:
    out = io.BytesIO()
    write_encrypted(out, box, context, {"a": 1}, [payload])
    return out.getvalue()


def opened(box: SecretBox, data: bytes, context: str = "c") -> bytes:
    manifest, chunks = read_encrypted(io.BytesIO(data), box, context)
    assert manifest == {"a": 1}
    return b"".join(chunks)


# -- fichier chiffré ------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [0, 10, (1 << 20) + 7])
def test_round_trip(size: int) -> None:
    box, payload = new_box(), os.urandom(size)
    assert opened(box, sealed(box, payload)) == payload


def test_unreadable_without_the_key_or_in_another_context() -> None:
    box, data = new_box(), sealed(new_box(), b"secret")
    with pytest.raises(BackupFileError):
        opened(box, data)
    mine = sealed(box, b"secret", "entreprise-a")
    with pytest.raises(BackupFileError):
        opened(box, mine, "entreprise-b")
    assert b"secret" not in mine


def test_altered_truncated_or_extended_file_refused() -> None:
    box = new_box()
    data = sealed(box, os.urandom(3 << 20))
    flipped = bytearray(data)
    flipped[len(data) // 2] ^= 1
    for bad in (bytes(flipped), data[:-1], data[: -(5 + 16)], data + b"x", b"n'importe quoi"):
        with pytest.raises(BackupFileError):
            opened(box, bad)


# -- conservation et réglages ---------------------------------------------------------------------
def test_retention_keeps_newest_and_last_verified() -> None:
    clock = FakeClock()
    rows = [
        Sauvegarde(id=str(i), statut="terminee", cree_le=clock.now - timedelta(days=i))
        for i in range(200)
    ]
    rows[150].statut = "verifiee"
    keep = kept(rows, Policy())
    assert {str(i) for i in range(7)} <= keep and "150" in keep
    assert len(keep) <= 7 + 8 + 3 + 1
    assert kept(rows, Policy(daily=1, weekly=0, monthly=0)) == {"0", "150"}
    assert kept([], Policy()) == set()
    with pytest.raises(ValidationError):
        Policy(daily=0)


def test_settings_require_an_offsite_copy(tmp_path: Path) -> None:
    base = {"VORPAL_BACKUP_DIR": str(tmp_path / "a")}
    with pytest.raises(ValidationError):
        BackupSettings.from_environ(base)
    with pytest.raises(ValidationError):
        BackupSettings.from_environ(base | {"VORPAL_BACKUP_OFFSITE_DIR": str(tmp_path / "a" / "b")})
    assert BackupSettings.from_environ(base | {"VORPAL_BACKUP_ALLOW_NO_OFFSITE": "1"}).offsite is None


def test_store_refuses_path_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        DirectoryStore(tmp_path / "s").path("../x")


# -- PostgreSQL réel ------------------------------------------------------------------------------
@dataclass
class World:
    admin_url: str
    control: Engine
    box: SecretBox
    service: BackupService
    clock: FakeClock
    slugs: list[str]
    tmp: Path

    def env(self) -> dict[str, str]:
        return {
            "VORPAL_BACKUP_DIR": str(self.tmp / "local"),
            "VORPAL_BACKUP_OFFSITE_DIR": str(self.tmp / "distant"),
        }


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    admin_url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    pg.tool_major("pg_dump")  # absent : échec visible, jamais un test ignoré en silence
    strategy = PostgresDedicatedStrategy(admin_url)
    control = create_engine(f"sqlite:///{tmp_path / 'control.db'}")
    migrate.upgrade(control)
    box, clock = new_box(), FakeClock()
    hasher = PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))
    provisioner = TenantProvisioner(control, strategy, box, hasher, load_catalog())
    slugs = [f"t{uuid.uuid4().hex[:12]}" for _ in range(2)]
    try:
        for slug in slugs:
            provisioner.provision_new(slug, slug, admin_email=f"{slug}@exemple.cd", admin_nom="A")
        (tmp_path / "distant").mkdir()
        (tmp_path / "distant" / OFFSITE_MARKER).touch()
        settings = BackupSettings(tmp_path / "local", tmp_path / "distant")
        service = BackupService(control, admin_url, box, settings, clock=clock)
        yield World(admin_url, control, box, service, clock, slugs, tmp_path)
    finally:
        for slug in slugs:
            strategy.drop(f"vorpal_{slug}")
        control.dispose()


def statuses(world: World) -> list[str]:
    with Session(world.control) as db:
        return list(db.scalars(select(Sauvegarde.statut).order_by(Sauvegarde.cree_le)))


def actions(world: World) -> list[str]:
    with Session(world.control) as db:
        return list(db.scalars(select(JournalControle.action).order_by(JournalControle.id)))


def files(world: World, place: str) -> list[Path]:
    found = (world.tmp / place).rglob("*")
    return [p for p in found if p.is_file() and p.name != OFFSITE_MARKER]


def test_backup_is_encrypted_copied_offsite_and_restorable(world: World) -> None:
    company = world.service.company(world.slugs[0])
    info = world.service.backup(company)
    local, remote = files(world, "local"), files(world, "distant")
    assert len(local) == len(remote) == 1 and local[0].read_bytes() == remote[0].read_bytes()
    assert local[0].stat().st_mode & 0o777 == 0o600
    assert b"PGDMP" not in local[0].read_bytes()
    assert statuses(world) == ["terminee"] and "backup.succeeded" in actions(world)

    local[0].write_bytes(b"abime")  # la copie distante prend le relais
    target = f"vorpal_r{uuid.uuid4().hex[:10]}"
    url = world.service._url
    with world.service.open_backup(info.id) as (manifest, dump):
        assert dump.stat().st_mode & 0o777 == 0o600
        assert manifest["comptages"]["public.vorpal_schema_versions"] >= 1
        assert manifest["versions_schema"] and manifest["entreprise_id"] == company.id
        with pg.connect(url, url.database or "postgres") as conn:
            conn.execute(f'CREATE DATABASE "{target}"')
        try:
            env = os.environ | {"PGPASSWORD": str(url.password or "")}
            subprocess.run(
                ["pg_restore", "--no-owner", "--no-password", "-h", str(url.host),
                 "-p", str(url.port or 5432), "-U", str(url.username), "-d", target, str(dump)],
                env=env, check=False, capture_output=True,
            )  # fmt: skip  (pg_restore 17+ signale un réglage inconnu du serveur 16)
            with pg.connect(url, target) as conn:
                assert pg.describe(conn)["comptages"] == manifest["comptages"]
        finally:
            with pg.connect(url, url.database or "postgres") as conn:
                conn.execute(f'DROP DATABASE "{target}" WITH (FORCE)')
    assert not dump.exists() and not dump.parent.exists()

    remote[0].write_bytes(b"abime aussi")
    with pytest.raises(BackupError, match="refusée"), world.service.open_backup(info.id):
        pass


def test_counts_come_from_the_dump_snapshot(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Une ligne écrite pendant la sauvegarde n'est ni comptée ni sauvegardée."""
    company = world.service.company(world.slugs[0])
    url = world.service._url
    with pg.connect(url, company.database) as conn:
        conn.execute("CREATE TABLE temoin (n int)")
        conn.execute("INSERT INTO temoin VALUES (1)")
    real = pg.dump

    def late_write(*args: object) -> object:
        with pg.connect(url, company.database) as conn:
            conn.execute("INSERT INTO temoin VALUES (2)")
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(pg, "dump", late_write)
    info = world.service.backup(company)
    with world.service.open_backup(info.id) as (manifest, dump):
        sql_text = subprocess.run(
            ["pg_restore", "--data-only", "--table=temoin", "-f", "-", str(dump)],
            check=True, capture_output=True, text=True,
        ).stdout  # fmt: skip
    assert manifest["comptages"]["public.temoin"] == 1
    assert "\n1\n" in sql_text and "\n2\n" not in sql_text


@pytest.mark.parametrize("failure", ["dump", "encryption", "disk", "offsite", "old_client"])
def test_failure_leaves_no_file_and_is_reported(
    world: World, monkeypatch: pytest.MonkeyPatch, failure: str, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise OSError(28, "No space left on device")

    if failure == "dump":
        world.service.settings = BackupSettings(world.tmp / "local", None, "/bin/false")
        monkeypatch.setattr(pg, "tool_major", lambda _: 16)
    elif failure == "encryption":
        monkeypatch.setattr("vorpal.plateforme.backup.service.write_encrypted", boom)
    elif failure == "disk":
        monkeypatch.setattr("vorpal.plateforme.backup.crypto._rechunk", boom)
    elif failure == "offsite":
        monkeypatch.setattr(DirectoryStore, "put", boom)
    else:
        monkeypatch.setattr(pg, "tool_major", lambda _: 12)
    with pytest.raises(BackupError):
        world.service.backup(world.service.company(world.slugs[0]))
    assert statuses(world) == ["echouee"] and "backup.failed" in actions(world)
    assert "sauvegarde échouée" in caplog.text
    assert not files(world, "distant")
    assert not [p for p in files(world, "local") if failure != "offsite" or p.suffix == ".partial"]
    with Session(world.control) as db:
        assert stale_companies(db, datetime.now(UTC) + timedelta(days=30))[0] == sorted(world.slugs)


def test_unmounted_offsite_fails_and_keeps_one_local_rescue_copy(world: World) -> None:
    (world.tmp / "distant" / OFFSITE_MARKER).unlink()
    company = world.service.company(world.slugs[0])
    for _ in range(2):
        world.clock.advance(days=1)
        with pytest.raises(BackupError, match="pas monté"):
            world.service.backup(company)
    assert statuses(world) == ["echouee", "echouee"]
    assert len(files(world, "local")) == 1 and not files(world, "distant")
    latest = world.service.history(company.id)[0]
    with world.service.open_backup(latest.id) as (manifest, dump):
        assert manifest["slug"] == company.slug and dump.stat().st_size > 0


def test_one_operation_per_company_and_orphans_closed(world: World) -> None:
    a, b = (world.service.company(s) for s in world.slugs)
    with world.service.lock(a.id):
        with pytest.raises(BackupBusyError):
            world.service.backup(a)
        world.service.backup(b)  # l'autre entreprise n'est pas bloquée
    with Session(world.control) as db:
        db.add(Sauvegarde(entreprise_id=a.id, chemin=f"{a.id}/mort.vbk", cree_le=world.clock.now))
        db.commit()
    world.service.backup(a)
    assert sorted(statuses(world)) == ["echouee", "terminee", "terminee"]


def test_retention_disabled_auto_and_freshness(world: World) -> None:
    company = world.service.company(world.slugs[0])
    world.service.set_policy(company.id, Policy(daily=2, weekly=0, monthly=0))
    for _ in range(4):
        world.clock.advance(days=1)
        assert world.service.run_scheduled(company.id) is not None
    assert len(world.service.history(company.id)) == 2
    assert len(files(world, "local")) == len(files(world, "distant")) == 2

    world.service.set_policy(company.id, Policy(daily=2, weekly=0, monthly=0, auto=False))
    world.clock.advance(days=6)
    assert world.service.run_scheduled(company.id) is None
    world.clock.advance(days=1)
    assert world.service.run_scheduled(company.id) is not None  # sécurité hebdomadaire
    with Session(world.control) as db:
        assert company.slug not in stale_companies(db, world.clock.now)[0]
        assert company.slug in stale_companies(db, world.clock.now + timedelta(days=9))[0]


def test_export_capacity_and_command_line(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    env = world.env() | {
        "VORPAL_CONTROL_DATABASE_URL": str(world.control.url),
        "VORPAL_ADMIN_DATABASE_URL": world.admin_url,
        "VORPAL_MASTER_KEY": generate_master_key("cli"),
    }
    slug = world.slugs[0]
    assert g3_backup.main(["sauvegarder", "--toutes"], env) == 0
    assert g3_backup.main(["lister", slug], env) == 0
    saved = world.service.history(world.service.company(slug).id)[0]
    capsys.readouterr()
    assert g3_backup.main(["controler", saved.id], env) == 0
    assert g3_backup.main(["politique", slug, "--automatique", "non"], env) == 1
    assert g3_backup.main(["politique", slug, "--automatique", "non", "--confirmer", slug], env) == 0
    assert "backup.policy.set" in actions(world)
    out = world.tmp / "export.zip"
    assert g3_backup.main(["exporter", slug, "--sortie", str(out)], env) == 0
    with zipfile.ZipFile(out) as archive:
        assert "public.vorpal_schema_versions.csv" in archive.namelist()
    assert g3_backup.main(["capacite"], env) == 0
    assert g3_backup.main(["sauvegarder", "inconnue"], env) == 1
    assert g3_backup.main(["capacite"], {}) == 2
    assert env["VORPAL_ADMIN_DATABASE_URL"] not in "".join(capsys.readouterr())
    report = g5_status.collect(str(world.control.url), None, str(world.tmp))
    assert "sauvegardes" in report


def test_scheduled_task(world: World) -> None:
    assert [d.type_tache for d in backup_schedules()] == [BACKUP_COMPANY]
    company = world.service.company(world.slugs[0])
    queue = TaskQueue(world.control, clock=world.clock)
    task = queue.enqueue(BACKUP_COMPANY, entreprise_id=company.id).task
    for env, ok in ((world.env(), True), ({}, False)):
        registry = HandlerRegistry()
        register_backup(registry, env, world.admin_url, world.box)
        handler = registry.get(BACKUP_COMPANY)
        assert handler is not None
        ctx = JobContext(task=task, control=world.control, clock=world.clock)
        if ok:
            result = handler(ctx)
            assert result is not None and result["sauvegardes"] == 1
        else:
            with pytest.raises(TaskError):
                handler(ctx)
    with Session(world.control) as db:
        assert db.get(Entreprise, company.id) is not None
