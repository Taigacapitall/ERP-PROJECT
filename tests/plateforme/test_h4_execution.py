"""Brique H4 : exécution d'un import de bout en bout, sur PostgreSQL réel (base de contrôle ET entreprises)."""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    READER_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.test_h3_routes import (
    BATCHES,
    activate,
    csv_bytes,
    preview,
    reader_records,
    snapshot,
)
from vorpal.core.import_refusals import LineConflict
from vorpal.core.security import Role, User
from vorpal.plateforme.api.routes import import_batches, import_execution
from vorpal.plateforme.audit.schema import MODULE_NAME, TENANT_MIGRATIONS, apply_schema
from vorpal.plateforme.control.models import Appartenance, Entreprise, Tache
from vorpal.plateforme.imports import execution, staging
from vorpal.plateforme.imports.job import IMPORTS_EXECUTE, import_runtime, register_import_execution
from vorpal.plateforme.jobs.compose import build_services
from vorpal.plateforme.jobs.context import HandlerRegistry
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.settings import JobsSettings
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

box = aw.box
world = aw.world

CUSTOMERS = (["code", "nom", "nif"], ["C1", "Alpha", "A1"], ["C2", "Beta", "B2"], ["C3", "Gamma", "G3"])
ACTOR = User("u", "h4", (Role("t", frozenset({"ventes.create", "ventes.view", "stock.create"})),))


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Remplace la fixture paramétrée : H4 se teste sur PostgreSQL seulement."""
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS h4 CASCADE"))
        conn.execute(text("CREATE SCHEMA h4"))
    eng = create_engine(url, connect_args={"options": "-csearch_path=h4"})
    yield eng
    eng.dispose()
    with admin.connect() as conn:
        conn.execute(text("DROP SCHEMA h4 CASCADE"))
    admin.dispose()


@pytest.fixture
def strategy() -> Iterator[PostgresDedicatedStrategy]:
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    real = PostgresDedicatedStrategy(url)
    for name in ("vorpal_acme", "vorpal_beta"):
        real.drop(name)
    yield real
    for name in ("vorpal_acme", "vorpal_beta"):
        real.drop(name)


class Kit:
    def __init__(self, world: World, strategy: PostgresDedicatedStrategy, box: Any) -> None:
        self.world, self.strategy, self.box = world, strategy, box
        activate(world)
        self.client, self.headers = self.login(ADMIN_A)
        self.queue = TaskQueue(world.control, clock=world.clock)

    def login(self, email: str) -> tuple[Any, dict[str, str]]:
        app = build_app(self.world, import_batches.router, import_execution.router)
        client = new_client(app)
        return client, csrf_headers(login_ok(client, email))

    def worker(self, name: str = "w1") -> tuple[Worker, Any]:
        entries = list(self.world.services.entries)
        runtime = import_runtime(self.world.control, self.strategy, self.box, entries)
        registry = HandlerRegistry()
        register_import_execution(registry, runtime, entries)
        worker = Worker(
            control=self.world.control, queue=self.queue, registry=registry, tenants=None,
            settings=JobsSettings(), clock=self.world.clock, stop=threading.Event(), worker_id=name,
        )  # fmt: skip
        return worker, runtime

    def run(self, name: str = "w1") -> None:
        worker, runtime = self.worker(name)
        try:
            worker.run(until_idle=True)
        finally:
            runtime.close()

    def prepare(self, template: str, rows: Any, **params: str) -> str:
        return str(preview(self.client, self.headers, template, csv_bytes(*rows), **params)["id"])

    def confirm(self, batch: str) -> dict[str, Any]:
        response = self.client.post(f"{BATCHES}/{batch}/confirm", headers=self.headers)
        assert response.status_code == 202, response.text
        return dict(response.json())

    def progress(self, batch: str) -> dict[str, Any]:
        return dict(self.client.get(f"{BATCHES}/{batch}/progress").json())

    def results(self, batch: str) -> list[dict[str, Any]]:
        return list(self.client.get(f"{BATCHES}/{batch}/results", params={"limit": 200}).json()["items"])

    def records(self, module: str = "ventes") -> dict[str, dict[str, Any]]:
        return reader_records(self.world, self.world.company_a, module)

    def audit_count(self, action: str) -> int:
        with self.world.runtime.acquire(self.world.company_a) as tenant, tenant.engine.connect() as conn:
            query = text("SELECT count(*) FROM plateforme_audit WHERE action = :a")
            return int(conn.scalar(query, {"a": action}))


@pytest.fixture
def kit(world: World, strategy: PostgresDedicatedStrategy, box: Any) -> Kit:
    return Kit(world, strategy, box)


class Killed(BaseException):
    """Imite la mort du processus : aucun gestionnaire d'erreur ne l'intercepte."""


def test_three_modules_without_duplicates(kit: Kit) -> None:
    batches = {
        "ventes": kit.prepare("customers", CUSTOMERS),
        "achats": kit.prepare("suppliers", (["code", "nom", "nom du contact"], ["F1", "Fourni", "Zoe"])),
        "stock": kit.prepare("articles", (["code", "nom", "seuil"], ["A1", "Sac", "2,5"])),
    }
    for batch in batches.values():
        assert kit.confirm(batch)["state"] == "running"
    kit.run()
    for module, batch in batches.items():
        assert kit.progress(batch)["state"] == "succeeded", kit.results(batch)
        assert kit.confirm(batch)["state"] == "succeeded"  # répété : sans effet
        assert len(kit.records(module)) == (3 if module == "ventes" else 1)
    assert kit.audit_count("IMPORT_CONFIRM") == 3 and kit.audit_count("IMPORT_FINISH") == 3
    assert kit.audit_count("CREATE_CUSTOMER") == 3


def test_updates_go_through_services(kit: Kit) -> None:
    for template, header in (("customers", "ventes"), ("suppliers", "achats"), ("articles", "stock")):
        first = kit.prepare(template, (["code", "nom"], ["X1", "Avant"]))
        kit.confirm(first)
        kit.run()
        second = kit.prepare(template, (["code", "nom"], ["X1", "Après"]), mode="update")
        kit.confirm(second)
        kit.run()
        assert kit.progress(second)["state"] == "succeeded", kit.results(second)
        assert kit.records(header)["X1"]["values"]["name"] == "Après"


@pytest.mark.parametrize("mode", ["create", "update"])
def test_death_between_write_and_trace(kit: Kit, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    if mode == "update":
        kit.confirm(kit.prepare("customers", CUSTOMERS))
        kit.run()
        rows = (["code", "nom"], ["C1", "N1"], ["C2", "N2"], ["C3", "N3"])
        batch = kit.prepare("customers", rows, mode="update")
    else:
        batch = kit.prepare("customers", CUSTOMERS)
    kit.confirm(batch)
    real = execution.SqlJournal.put
    died = []

    def put(self: execution.SqlJournal, key: str, state: str, code: str | None = None) -> None:
        if state == "done" and key.split(":")[1] == "3" and not died:
            died.append(key)
            raise Killed
        real(self, key, state, code)

    monkeypatch.setattr(execution.SqlJournal, "put", put)
    with pytest.raises(Killed):
        kit.run("mort")
    assert kit.progress(batch)["state"] == "running"
    kit.world.clock.advance(seconds=3600)  # bail expiré
    client, headers = kit.login(ADMIN_A)
    kit.client, kit.headers = client, headers
    kit.run("releve")
    assert kit.progress(batch)["state"] == "succeeded", kit.results(batch)
    assert len(kit.records()) == 3
    assert kit.audit_count("CREATE_CUSTOMER") <= 3
    if mode == "update":
        assert kit.records()["C2"]["values"]["name"] == "N2"
        assert kit.records()["C2"]["version"] == 2  # écrit UNE fois


def test_partial_failure_then_resume(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    batch = kit.prepare("customers", CUSTOMERS)
    kit.confirm(batch)
    real = execution.SqlJournal.put

    def put(self: execution.SqlJournal, key: str, state: str, code: str | None = None) -> None:
        if key.split(":")[1] == "3":
            raise RuntimeError("valeur secrète du fichier")
        real(self, key, state, code)

    monkeypatch.setattr(execution.SqlJournal, "put", put)
    for _ in range(5):
        kit.run()
        kit.world.clock.advance(seconds=4000)
    kit.client, kit.headers = kit.login(ADMIN_A)
    progress = kit.progress(batch)
    assert (progress["state"], progress["stop_code"], progress["done"]) == ("partial", "execution_error", 1)
    assert [r["result"] for r in kit.results(batch)] == ["done", "not_executed", "not_executed"]
    with Session(kit.world.control) as db:
        assert all("secrète" not in (t.erreur or "") for t in db.scalars(select(Tache)))
    monkeypatch.setattr(execution.SqlJournal, "put", real)
    kit.confirm(batch)
    kit.run()
    assert kit.progress(batch)["state"] == "succeeded"
    assert len(kit.records()) == 3


def test_conflict_since_preview_never_overwrites(kit: Kit) -> None:
    kit.confirm(kit.prepare("customers", CUSTOMERS))
    kit.run()
    batch = kit.prepare("customers", (["code", "nom"], ["C1", "Import"], ["C2", "Import2"]), mode="update")
    with kit.world.runtime.acquire(kit.world.company_a) as tenant:
        tenant.module("ventes").customer_service.update_customer(ACTOR, "C1", name="Saisi à la main")  # type: ignore[attr-defined]
    kit.confirm(batch)
    kit.run()
    assert kit.progress(batch)["state"] == "partial"
    assert [(r["result"], r["reason"]) for r in kit.results(batch)] == [
        ("conflict", "changed_since_preview"), ("done", None)]  # fmt: skip
    assert kit.records()["C1"]["values"]["name"] == "Saisi à la main"
    with kit.world.runtime.acquire(kit.world.company_a) as tenant:  # version imposée par le service
        writer = tenant.module("ventes").import_writer.bind(ACTOR)  # type: ignore[attr-defined]
        with pytest.raises(LineConflict, match="changed_since_preview"):
            writer.update("C1", {"name": "Périmé"}, 1)


def test_permission_revoked_during_execution(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    batch = kit.prepare("customers", CUSTOMERS)
    kit.confirm(batch)
    real = execution.SqlJournal.put

    def put(self: execution.SqlJournal, key: str, state: str, code: str | None = None) -> None:
        real(self, key, state, code)
        if state == "done":
            with Session(kit.world.control) as db:
                db.execute(update(Appartenance).where(
                    Appartenance.entreprise_id == kit.world.company_a).values(actif=False))  # fmt: skip
                db.commit()

    monkeypatch.setattr(execution.SqlJournal, "put", put)
    kit.run()
    with kit.world.runtime.acquire(kit.world.company_a) as tenant:
        run = execution.get_execution(tenant.engine, batch)
        assert run is not None and run.stop_code == "permission_revoked"
        assert execution.journal_counts(tenant.engine, batch)["done"] == 1
    assert len(kit.records()) == 1


def test_confirm_requires_write_permission(kit: Kit) -> None:
    batch = kit.prepare("customers", CUSTOMERS)
    client, headers = kit.login(READER_A)
    assert client.post(f"{BATCHES}/{batch}/confirm", headers=headers).status_code == 403
    assert kit.progress(batch)["state"] == "ready"


def test_two_workers_one_executor(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    batch = kit.prepare("customers", CUSTOMERS)
    kit.confirm(batch)
    kit.queue.enqueue(IMPORTS_EXECUTE, entreprise_id=kit.world.company_a, payload={"batch_id": batch})
    inside, release = threading.Event(), threading.Event()
    real = execution.SqlJournal.put

    def put(self: execution.SqlJournal, key: str, state: str, code: str | None = None) -> None:
        if not inside.is_set():
            inside.set()
            assert release.wait(30)
        real(self, key, state, code)

    monkeypatch.setattr(execution.SqlJournal, "put", put)
    first, first_runtime = kit.worker("w1")
    second, second_runtime = kit.worker("w2")
    thread = threading.Thread(target=first.run_once)
    thread.start()
    try:
        assert inside.wait(30)
        second.run_once()  # verrou pris : échec relançable, rien n'est écrit
        # En cours : ni annulable, ni expiré, ni purgé, même après l'échéance.
        assert kit.client.post(f"{BATCHES}/{batch}/cancel", headers=kit.headers).status_code == 409
        with kit.world.runtime.acquire(kit.world.company_a) as tenant:
            later = kit.world.clock() + timedelta(days=90)
            staging.cancel_batch(tenant.engine, batch, later)
            assert staging.purge(tenant.engine, later) == {"expired": 0, "lines": 0, "batches": 0}
    finally:
        release.set()
        thread.join(60)
        first_runtime.close()
        second_runtime.close()
    with Session(kit.world.control) as db:
        errors = [t.erreur or "" for t in db.scalars(select(Tache).where(Tache.statut == "en_attente"))]
    assert len(errors) == 1 and "déjà en cours" in errors[0]
    assert kit.progress(batch)["state"] == "succeeded"
    assert len(kit.records()) == 3 and kit.audit_count("IMPORT_FINISH") == 1


_HOLDER = """
import sys
from sqlalchemy import create_engine
from vorpal.plateforme.imports.execution import batch_lock
with batch_lock(create_engine(sys.argv[1]), "lot") as probe:
    print("pris" if probe else "refusé", flush=True)
    sys.stdin.read()
"""


def test_lock_is_released_when_the_process_is_killed(engine: Engine) -> None:
    url = engine.url.render_as_string(hide_password=False)
    child = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    assert child.stdout is not None and child.stdout.readline().strip() == "pris"
    with execution.batch_lock(engine, "lot") as probe:
        assert probe is None
    child.kill()
    child.wait()
    for _ in range(1000):
        with execution.batch_lock(engine, "lot") as probe:
            if probe is not None:
                return
    pytest.fail("verrou non libéré")


def test_isolation(kit: Kit) -> None:
    batch = kit.prepare("customers", CUSTOMERS)
    before = snapshot(kit.world, kit.world.company_b)
    other, headers = kit.login(ADMIN_B)
    assert other.post(f"{BATCHES}/{batch}/confirm", headers=headers).status_code == 404
    assert other.get(f"{BATCHES}/{batch}/results").status_code == 404
    kit.confirm(batch)
    kit.queue.enqueue(IMPORTS_EXECUTE, entreprise_id=kit.world.company_b, payload={"batch_id": batch})
    kit.run()
    assert snapshot(kit.world, kit.world.company_b) == before
    assert len(kit.records()) == 3


def test_results_csv_is_protected_against_formulas(kit: Kit) -> None:
    batch = kit.prepare("articles", (["code", "nom"], ["=1+1", "Piège"]))
    kit.confirm(batch)
    kit.run()
    response = kit.client.get(f"{BATCHES}/{batch}/results.csv")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[1][2] == "'=1+1" and rows[1][3] == "done"


def test_migration_of_an_existing_company(engine: Engine) -> None:
    from vorpal.core.db import SchemaMigrationManager

    SchemaMigrationManager(engine).apply(MODULE_NAME, {k: v for k, v in TENANT_MIGRATIONS.items() if k <= 4})
    assert "plateforme_import_journal" not in inspect(engine).get_table_names(schema="h4")
    assert apply_schema(engine) == 5 and apply_schema(engine) == 5
    assert {"plateforme_import_journal", "plateforme_import_executions"} <= set(
        inspect(engine).get_table_names(schema="h4"))  # fmt: skip


def test_the_real_worker_wiring_runs_an_import(
    world: World, strategy: PostgresDedicatedStrategy, engine: Engine, box: Any
) -> None:
    """``build_services`` (celui de ``python -m vorpal.plateforme.jobs run``), avec sa propre configuration."""
    key = generate_master_key("k1")
    worker_box = SecretBox(KeyRing.from_entries([key]))
    kit = Kit(world, strategy, box)
    batch = kit.prepare("customers", CUSTOMERS)
    kit.confirm(batch)
    with Session(world.control) as db:  # identifiants rechiffrés avec la clé donnée au worker
        for company in db.scalars(select(Entreprise).where(Entreprise.identifiants_chiffres.is_not(None))):
            context = credentials_context(company.id)
            assert company.identifiants_chiffres is not None
            clear = box.decrypt_text(company.identifiants_chiffres, context)
            company.identifiants_chiffres = worker_box.encrypt(clear, context)
        db.commit()
    control_url = engine.url.render_as_string(hide_password=False)
    services = build_services({
        "VORPAL_CONTROL_DATABASE_URL": f"{control_url}?options=-csearch_path%3Dh4",
        "VORPAL_ADMIN_DATABASE_URL": os.environ["VORPAL_TEST_DATABASE_URL"],
        "VORPAL_MASTER_KEY": key,
    })  # fmt: skip
    try:
        Worker(
            control=services.control, queue=services.queue, registry=services.registry,
            tenants=services.tenants, settings=services.settings, stop=threading.Event(), worker_id="reel",
            clock=world.clock,
        ).run(until_idle=True)  # fmt: skip
    finally:
        services.close()
    with world.runtime.acquire(world.company_a) as tenant:
        assert execution.journal_counts(tenant.engine, batch)["done"] == 3


@pytest.mark.skipif(not os.environ.get("VORPAL_H4_VOLUME"), reason="VORPAL_H4_VOLUME=50000 pour le volume")
def test_volume(kit: Kit) -> None:
    count = int(os.environ["VORPAL_H4_VOLUME"])
    rows = [["code", "nom"], *[[f"A{i:06d}", f"Article {i}"] for i in range(count)]]
    batch = kit.prepare("articles", rows)
    kit.confirm(batch)
    started = time.monotonic()
    kit.run()
    print(f"\nH4 volume : {count} lignes en {time.monotonic() - started:.0f} s")
    with kit.world.runtime.acquire(kit.world.company_a) as tenant:
        assert execution.journal_counts(tenant.engine, batch)["done"] == count
        with tenant.engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM stock_items")) == count
