"""Tests de la brique G1 : journal d'audit persistant (chaîne SHA-256 du Core, ajout seul, concurrence)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from vorpal.core.audit import AuditLog
from vorpal.plateforme.audit.persistent_audit import AuditError, PersistentAuditLog
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, apply_schema

T0 = datetime(2026, 11, 29, 8, 0, tzinfo=UTC)


@pytest.fixture
def tenant(engine: Engine) -> Engine:
    """Base d'entreprise vierge (SQLite ou schéma PostgreSQL) avec le schéma G1 appliqué."""
    apply_schema(engine)
    return engine


@pytest.fixture
def log(tenant: Engine) -> PersistentAuditLog:
    return PersistentAuditLog(tenant)


def _fill(log: PersistentAuditLog, n: int = 3) -> None:
    for i in range(n):
        log.record("alice", "create", "client", f"C{i}", None, {"nom": f"Client {i}"},
                   T0 + timedelta(seconds=i))


def test_schema_is_applied_once_and_reapplying_is_harmless(tenant: Engine) -> None:
    # D7 : la version 2 (journal des changements) s'ajoute à la version 1 (audit, événements).
    assert apply_schema(tenant) == LATEST_TENANT_VERSION == 2
    assert apply_schema(tenant) == LATEST_TENANT_VERSION


def test_empty_log_is_valid(log: PersistentAuditLog) -> None:
    assert log.entries == () and log.count() == 0 and log.verify_chain()


def test_records_are_numbered_chained_and_verifiable(log: PersistentAuditLog) -> None:
    _fill(log, 4)
    entries = log.entries
    assert [e.seq for e in entries] == [1, 2, 3, 4]
    assert all(entries[i].prev_hash == entries[i - 1].entry_hash for i in range(1, 4))
    assert log.count() == 4 and log.verify_chain()


def test_same_sha256_chain_as_the_core_in_memory_log(log: PersistentAuditLog) -> None:
    memory = AuditLog()
    for i in range(3):
        before: dict[str, object] = {"total": "10"}
        after: dict[str, object] = {"total": "12"}
        when = T0 + timedelta(minutes=i)
        persisted = log.record("bob", "update", "facture", f"F{i}", before, after, when)
        reference = memory.record("bob", "update", "facture", f"F{i}", before, after, when)
        assert persisted.entry_hash == reference.entry_hash
    assert log.verify_chain() and memory.verify_chain()


def test_chain_verifies_after_restart_and_continues(tenant: Engine) -> None:
    _fill(PersistentAuditLog(tenant), 3)
    restarted = PersistentAuditLog(tenant)  # nouvelle instance = redémarrage de l'application
    assert restarted.verify_chain() and len(restarted.entries) == 3
    entry = restarted.record("alice", "delete", "client", "C0", {"nom": "x"}, None)
    assert entry.seq == 4 and entry.prev_hash == restarted.entries[2].entry_hash
    assert restarted.verify_chain()


def test_returned_entry_equals_the_one_read_back(log: PersistentAuditLog) -> None:
    returned = log.record("é", "create", "cl", "1", None, {"montant": Decimal("12.50"), "ville": "Kolwezi"}, T0)
    assert log.entries == (returned,)
    assert returned.after == {"montant": "12.50", "ville": "Kolwezi"}  # Decimal relu comme texte (default=str)


def test_timestamp_offset_and_microseconds_survive_verification(log: PersistentAuditLog) -> None:
    ts = datetime(2026, 11, 29, 10, 0, 0, 123456, tzinfo=timezone(timedelta(hours=2)))
    log.record("alice", "create", "client", "C1", None, None, ts)
    assert log.entries[0].timestamp == ts and log.entries[0].timestamp.utcoffset() == timedelta(hours=2)
    assert log.verify_chain()


def test_caller_mutation_after_record_cannot_break_the_chain(log: PersistentAuditLog) -> None:
    payload: dict[str, object] = {"lignes": [1, 2]}
    log.record("alice", "create", "facture", "F1", None, payload, T0)
    payload["lignes"] = [999]
    assert log.verify_chain()


def test_updates_and_deletes_are_refused_by_the_database(log: PersistentAuditLog, tenant: Engine) -> None:
    _fill(log, 2)
    with pytest.raises(DBAPIError), tenant.begin() as conn:
        conn.execute(text("UPDATE plateforme_audit SET action = 'x' WHERE seq = 1"))
    with pytest.raises(DBAPIError), tenant.begin() as conn:
        conn.execute(text("DELETE FROM plateforme_audit WHERE seq = 2"))
    assert log.verify_chain() and log.count() == 2


def _disable_append_only(engine: Engine) -> None:
    """Simule un attaquant qui contourne le verrou de la base (propriétaire de la base)."""
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE plateforme_audit DISABLE TRIGGER USER"))
        else:
            conn.execute(text("DROP TRIGGER plateforme_audit_pas_update"))
            conn.execute(text("DROP TRIGGER plateforme_audit_pas_delete"))


@pytest.mark.parametrize(
    "tamper",
    [
        "UPDATE plateforme_audit SET apres = '{\"nom\": \"Pirate\"}' WHERE seq = 2",
        "UPDATE plateforme_audit SET utilisateur = 'mallory' WHERE seq = 1",
        "UPDATE plateforme_audit SET horodatage = '2020-01-01T00:00:00+00:00' WHERE seq = 3",
        "UPDATE plateforme_audit SET entry_hash = '" + "a" * 64 + "' WHERE seq = 2",
        "UPDATE plateforme_audit SET prev_hash = '" + "b" * 64 + "' WHERE seq = 3",
        "UPDATE plateforme_audit SET horodatage = 'pas une date' WHERE seq = 2",
        "DELETE FROM plateforme_audit WHERE seq = 2",  # trou au milieu
        "DELETE FROM plateforme_audit WHERE seq = 4",  # troncature de fin
        "DELETE FROM plateforme_audit",  # effacement total
    ],
)
def test_any_tampering_is_detected(log: PersistentAuditLog, tenant: Engine, tamper: str) -> None:
    _fill(log, 4)
    assert log.verify_chain()
    _disable_append_only(tenant)
    with tenant.begin() as conn:
        conn.execute(text(tamper))
    assert not log.verify_chain()


def test_concurrent_writers_get_unique_consecutive_numbers(tenant: Engine) -> None:
    errors: list[BaseException] = []

    def worker(n: int) -> None:
        try:
            writer = PersistentAuditLog(tenant)
            for i in range(5):
                writer.record(f"u{n}", "create", "client", f"{n}-{i}", None, {"n": n, "i": i}, T0)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    log = PersistentAuditLog(tenant)
    assert [e.seq for e in log.entries] == list(range(1, 41))
    assert log.verify_chain()


def test_missing_schema_gives_a_clear_error(engine: Engine) -> None:
    with pytest.raises(AuditError):
        PersistentAuditLog(engine).record("alice", "create", "client", "C1")
