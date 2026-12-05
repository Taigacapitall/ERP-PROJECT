"""D3 / Ventes : version, updated_at, deleted_at, UUID client, concurrence optimiste, migration."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from tests.ventes.d3_world import World
from vorpal.core.errors import ConflictError
from vorpal.modules.ventes.adapters.persistence.migrations import (
    MIGRATIONS,
    SYNC_INDEXES,
    SYNC_TABLES,
    add_sync_columns_v2,
    create_schema_v1,
    downgrade_sync_columns_v2,
)
from vorpal.modules.ventes.domain.errors import (
    SalesComplianceError,
    SalesConflictError,
    SalesNotFoundError,
)
from vorpal.modules.ventes.ports.versioning import (
    DuplicateIdError,
    MetaCapture,
    VersionConflictError,
)


# ------------------------------------------------------------------ version / updated_at
def test_creation_starts_at_version_one(world: World) -> None:
    cap = MetaCapture()
    world.cs.create_customer(world.actor, name="A", capture=cap)
    assert cap.meta is not None and cap.meta.version == 1 and cap.meta.deleted_at is None
    assert cap.meta.updated_at.tzinfo is not None


def test_update_increments_version_and_updated_at(world: World) -> None:
    cid = world.customer("A")
    first = MetaCapture()
    world.cs.update_customer(world.actor, cid, name="B", capture=first)
    assert first.meta is not None and first.meta.version == 2
    time.sleep(0.01)
    second = MetaCapture()
    world.cs.deactivate_customer(world.actor, cid, capture=second)
    assert second.meta is not None and second.meta.version == 3
    assert second.meta.updated_at > first.meta.updated_at


def test_legacy_save_path_still_bumps_version(world: World) -> None:
    """Un appel sans expected_version (comportement historique) incremente quand meme la version."""
    cid = world.customer("A")
    world.cs.update_customer(world.actor, cid, name="B")
    got = world.q.customers.get_versioned(cid)
    assert got is not None and got.meta.version == 2 and got.entity.name == "B"


# ------------------------------------------------------------------ UUID fournis par le client
def test_client_supplied_uuids_for_the_three_entities(world: World) -> None:
    cid, pid, iid = (str(uuid.uuid4()) for _ in range(3))
    world.customer("A", customer_id=cid)
    world.pay(cid, payment_id=pid)
    world.draft(cid, invoice_id=iid)
    q = world.ventes.queries
    assert q is not None
    assert q.customers.get_versioned(cid) is not None
    assert q.payments.get_versioned(pid) is not None
    assert q.invoices.get_versioned(iid) is not None


def test_duplicate_uuid_is_rejected_for_each_entity(world: World) -> None:
    cid, pid, iid = (str(uuid.uuid4()) for _ in range(3))
    world.customer("A", customer_id=cid)
    world.pay(cid, payment_id=pid)
    world.draft(cid, invoice_id=iid)
    with pytest.raises(ConflictError):
        world.customer("Autre", customer_id=cid)
    with pytest.raises(DuplicateIdError):
        world.pay(cid, payment_id=pid)
    with pytest.raises(DuplicateIdError):
        world.draft(cid, invoice_id=iid)
    # rien n'a ete ecrase
    got = world.q.customers.get_versioned(cid)
    assert got is not None and got.entity.name == "A" and got.meta.version == 1


def test_concurrent_creation_with_same_uuid_creates_one(world: World) -> None:
    if world.dialect != "postgresql":
        pytest.skip("concurrence reelle : PostgreSQL")
    shared = str(uuid.uuid4())
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def run() -> None:
        barrier.wait()
        try:
            world.customer("X", customer_id=shared)
            outcomes.append("ok")
        except ConflictError:
            outcomes.append("conflict")

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["conflict", "ok"]
    page = world.q.customers.list(limit=10)
    assert len(page.items) == 1


# ------------------------------------------------------------------ concurrence optimiste
def test_stale_version_is_rejected_and_correct_one_accepted(world: World) -> None:
    cid = world.customer("A")
    world.cs.update_customer(world.actor, cid, name="B", expected_version=1)
    with pytest.raises(VersionConflictError) as err:
        world.cs.update_customer(world.actor, cid, name="C", expected_version=1)
    assert err.value.current_version == 2 and err.value.code == "version_conflict"
    got = world.q.customers.get_versioned(cid)
    assert got is not None and got.entity.name == "B" and got.meta.version == 2


def test_unknown_entity_with_expected_version_is_not_found(world: World) -> None:
    with pytest.raises(SalesNotFoundError):
        world.cs.update_customer(world.actor, "absent", name="x", expected_version=1)


def test_payment_cancel_is_guarded(world: World) -> None:
    cid = world.customer("A")
    pid = world.pay(cid)
    with pytest.raises(VersionConflictError):
        world.classic.cancel_payment(world.actor, pid, expected_version=7)
    cap = MetaCapture()
    world.classic.cancel_payment(world.actor, pid, expected_version=1, capture=cap)
    assert cap.meta is not None and cap.meta.version == 2


def test_two_concurrent_updates_exactly_one_wins(world: World) -> None:
    """Verification atomique au niveau de la persistance (PostgreSQL : verrou de ligne + reevaluation)."""
    if world.dialect != "postgresql":
        pytest.skip("concurrence reelle : PostgreSQL")
    cid = world.customer("A")
    barrier = threading.Barrier(4)
    results: list[str] = []
    lock = threading.Lock()

    def run(name: str) -> None:
        barrier.wait()
        try:
            world.cs.update_customer(world.actor, cid, name=name, expected_version=1)
            outcome = "ok"
        except VersionConflictError:
            outcome = "conflict"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=run, args=(f"N{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["conflict", "conflict", "conflict", "ok"]
    got = world.q.customers.get_versioned(cid)
    assert got is not None and got.meta.version == 2


# ------------------------------------------------------------------ suppression logique
def test_soft_delete_draft_hides_it_and_reserves_the_id(world: World) -> None:
    cid = world.customer("A")
    iid = world.draft(cid)
    cap = MetaCapture()
    world.inv.delete_draft(world.actor, iid, expected_version=1, capture=cap)
    assert cap.meta is not None and cap.meta.version == 2 and cap.meta.deleted_at is not None
    q = world.q.invoices
    assert q.get_versioned(iid) is None
    assert q.list(limit=10).items == ()
    shown = q.list(limit=10, include_deleted=True).items
    assert [i.versioned.entity.id for i in shown] == [iid]
    assert shown[0].versioned.meta.deleted_at is not None
    with pytest.raises(DuplicateIdError):
        world.draft(cid, invoice_id=iid)
    with pytest.raises(SalesNotFoundError):
        world.inv.delete_draft(world.actor, iid)


def test_only_a_draft_without_number_can_be_deleted(world: World) -> None:
    cid = world.customer("A")
    iid = world.draft(cid)
    world.classic.issue_invoice(world.actor, iid)
    with pytest.raises(SalesComplianceError):
        world.inv.delete_draft(world.actor, iid)


def test_delete_with_stale_version_is_refused(world: World) -> None:
    iid = world.draft(world.customer("A"))
    with pytest.raises(VersionConflictError):
        world.inv.delete_draft(world.actor, iid, expected_version=9)
    assert world.q.invoices.get_versioned(iid) is not None


def test_deleted_entities_are_ignored_by_legacy_reads(world: World) -> None:
    iid = world.draft(world.customer("A"))
    world.inv.delete_draft(world.actor, iid)
    assert world.ventes.uow_factory is not None
    with world.ventes.uow_factory() as uow:
        assert uow.invoices.get(iid) is None
        assert uow.invoices.list_all() == []


def test_sales_conflict_is_a_conflict_error() -> None:
    assert issubclass(SalesConflictError, ConflictError)


# ------------------------------------------------------------------ migration depuis la version precedente
def _legacy_engine(tmp_path: Path) -> Engine:
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    create_schema_v1(eng)
    downgrade_sync_columns_v2(eng)  # reproduit le schema d'avant D3
    return eng


def test_migration_adds_columns_to_historic_data(tmp_path: Path) -> None:
    eng = _legacy_engine(tmp_path)
    cols = {c["name"] for c in inspect(eng).get_columns("ventes_customers")}
    assert not {"version", "updated_at", "deleted_at"} & cols
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO ventes_customers (id, name, contacts_json, payment_terms_days, payment_terms_label,"
            " preferred_currency, is_active) VALUES ('old1', 'Ancien', '[]', 30, 'Net 30 jours', 'USD', 1)"
        ))
    add_sync_columns_v2(eng)
    add_sync_columns_v2(eng)  # idempotente
    for table in SYNC_TABLES:
        names = {c["name"] for c in inspect(eng).get_columns(table)}
        assert {"version", "updated_at", "deleted_at"} <= names
    indexes = {i["name"] for t in SYNC_TABLES for i in inspect(eng).get_indexes(t)}
    assert {name for name, _t, _c in SYNC_INDEXES} <= indexes
    with eng.connect() as conn:
        row = conn.execute(text("SELECT version, updated_at, deleted_at FROM ventes_customers")).one()
    assert row.version == 1 and row.updated_at is not None and row.deleted_at is None
    eng.dispose()


def test_fresh_database_runs_both_steps_without_error(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    for step in sorted(MIGRATIONS):
        MIGRATIONS[step](eng)
    assert "version" in {c["name"] for c in inspect(eng).get_columns("ventes_payments")}
    eng.dispose()


def test_downgrade_removes_the_columns(tmp_path: Path) -> None:
    eng = create_engine(f"sqlite:///{tmp_path / 'down.db'}")
    for step in sorted(MIGRATIONS):
        MIGRATIONS[step](eng)
    downgrade_sync_columns_v2(eng)
    for table in SYNC_TABLES:
        assert not {"version", "updated_at", "deleted_at"} & {c["name"] for c in inspect(eng).get_columns(table)}
    eng.dispose()


def test_updated_at_is_utc_aware(world: World) -> None:
    cid = world.customer("A")
    got = world.q.customers.get_versioned(cid)
    assert got is not None and got.meta.updated_at.utcoffset() == UTC.utcoffset(None)


def test_migration_from_the_previous_version_on_the_real_database(world: World) -> None:
    """Base creee avant D3 (SQLite ou PostgreSQL) : donnees conservees, colonnes et index ajoutes, idempotent."""
    cid = world.customer("historique")
    downgrade_sync_columns_v2(world.engine)  # retour au schema d'avant D3
    before = {c["name"] for c in inspect(world.engine).get_columns("ventes_customers")}
    assert not {"version", "updated_at", "deleted_at"} & before
    add_sync_columns_v2(world.engine)
    add_sync_columns_v2(world.engine)
    with world.engine.connect() as conn:
        row = conn.execute(text("SELECT name, version, updated_at, deleted_at FROM ventes_customers")).one()
    assert (row.name, row.version, row.deleted_at) == ("historique", 1, None) and row.updated_at is not None
    columns = {c["name"]: c for c in inspect(world.engine).get_columns("ventes_customers")}
    assert columns["version"]["nullable"] is False and columns["updated_at"]["nullable"] is False
    assert columns["deleted_at"]["nullable"] is True
    indexes = {i["name"] for t in SYNC_TABLES for i in inspect(world.engine).get_indexes(t)}
    assert {name for name, _t, _c in SYNC_INDEXES} <= indexes
    # le module fonctionne apres migration : lecture, ecriture gardee
    assert world.q.customers.get_versioned(cid) is not None
    world.cs.update_customer(world.actor, cid, name="apres", expected_version=1)
