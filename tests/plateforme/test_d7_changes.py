"""Brique D7 : journal des changements (triggers, ordre, atomicité, amorçage, compactage, lecture).

Trois familles, toutes sur SQLite ET PostgreSQL sauf mention :
- le registre ``change_entities.json`` et la configuration ;
- le mécanisme, sur des tables de la forme des tables Ventes (fixture ``shaped``) ;
- l'intégration avec le VRAI module Ventes (fixture ``ventes``) : services, versions, suppressions logiques.
La route HTTP, la migration des entreprises et le refus d'une base en retard : ``test_d7_changes_api.py``.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError

from tests.plateforme import d7_world as d7w
from tests.plateforme.d7_world import (
    ALL_TYPES,
    TABLES,
    Shaped,
    entries,
    latest,
    make_shaped,
)
from vorpal.core.errors import VorpalError
from vorpal.plateforme.audit.changes import (
    DEFAULT_ENTITIES_PATH,
    ChangesError,
    TrackedEntity,
    compact_changes,
    install_change_tracking,
    load_entities,
    parse_entities,
    pending_tracking,
    read_changes,
    stale_reason,
    tracked_types,
)
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, TENANT_MIGRATIONS
from vorpal.plateforme.settings import ChangesSettings

# Fixtures (rattachées par nom : pytest les trouve dans ce module).
shaped = d7w.shaped
shaped_pg = d7w.shaped_pg
bare = d7w.bare
ventes = d7w.ventes

FUTURE = datetime.now(UTC) + timedelta(days=3650)


# -- registre et configuration -------------------------------------------------------------------------------
class TestRegistry:
    def test_the_six_entities_are_registered(self) -> None:
        assert set(TABLES) == {"customer", "payment", "invoice", "quote", "order", "supplier_invoice"}

    def test_permissions_exist_in_the_real_catalog(self) -> None:
        from vorpal.plateforme.catalog import load_catalog
        from vorpal.plateforme.security.rbac import known_permissions

        known = known_permissions(load_catalog())
        assert {e.permission for e in load_entities()} <= known

    def test_modules_exist_in_the_catalog(self) -> None:
        from vorpal.plateforme.catalog import load_catalog

        names = {entry.name for entry in load_catalog()}
        assert {e.module for e in load_entities()} <= names

    def test_href_is_a_d5_read_path(self) -> None:
        entity = next(e for e in load_entities() if e.entity_type == "customer")
        assert entity.href("C1") == "/api/v1/customers/C1"

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda d: d.update(version=2),
            lambda d: d.update(entities=[]),
            lambda d: d["entities"][0].update(table="ventes_customers; DROP TABLE x"),
            lambda d: d["entities"][0].update(entity_type="Customer"),
            lambda d: d["entities"][0].update(permission="ventesview"),
            lambda d: d["entities"][0].update(read_path="/customers"),
            lambda d: d["entities"][0].update(read_path="/{id}/{id}"),
            lambda d: d["entities"][0].pop("module"),
            lambda d: d["entities"][0].update(extra="x"),
            lambda d: d["entities"].append(dict(d["entities"][0])),
        ],
    )
    def test_a_bad_registry_is_refused(self, mutate: Any) -> None:
        data = json.loads(DEFAULT_ENTITIES_PATH.read_text(encoding="utf-8"))
        mutate(data)
        with pytest.raises(ChangesError) as info:
            parse_entities(data)
        assert info.value.code == "changes_registry_invalid"

    def test_unsafe_identifier_never_reaches_sql(self, bare: Shaped) -> None:
        # type d'entité hors liste blanche : refusé avant toute instruction de pose du trigger
        bad_type = TrackedEntity("Bad Type", "ventes", "ventes_customers", "ventes.view", "/c/{id}")
        with pytest.raises(ChangesError) as info:
            install_change_tracking(bare.engine, [bad_type])
        assert info.value.code == "changes_registry_invalid"
        assert tracked_types(bare.engine) == set()
        # nom de table hostile : ne désigne aucune table, rien n'est exécuté
        evil = TrackedEntity("customer", "ventes", 'x"; DROP TABLE ventes_orders; --', "ventes.view", "/c/{id}")
        assert install_change_tracking(bare.engine, [evil])[0].status == "skipped"
        assert "ventes_orders" in inspect(bare.engine).get_table_names()

    def test_retention_default_and_environment(self) -> None:
        assert ChangesSettings.from_environ({}).tombstone_retention_days == 90
        assert ChangesSettings.from_environ({"VORPAL_CHANGES_TOMBSTONE_DAYS": "30"}).tombstone_retention_days == 30

    @pytest.mark.parametrize("raw", ["0", "-1", "abc", "99999"])
    def test_retention_refuses_bad_values(self, raw: str) -> None:
        with pytest.raises(Exception, match=r"tombstone|entier"):
            ChangesSettings.from_environ({"VORPAL_CHANGES_TOMBSTONE_DAYS": raw})

    def test_schema_version_two_is_registered(self) -> None:
        assert LATEST_TENANT_VERSION == 5 and set(TENANT_MIGRATIONS) == {1, 2, 3, 4, 5}


# -- 1, 4, 5 : une écriture produit une entrée ; INSERT / UPDATE / DELETE / enfants ---------------------------
class TestCapture:
    def test_insert_update_and_soft_delete_are_captured(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        first = latest(entries(shaped.engine))[("invoice", "F1")]
        assert (first.op, first.version) == ("upsert", 1)
        shaped.save("invoice", "F1")
        second = latest(entries(shaped.engine))[("invoice", "F1")]
        assert (second.op, second.version) == ("upsert", 2) and second.seq > first.seq
        shaped.save("invoice", "F1", delete=True)
        third = latest(entries(shaped.engine))[("invoice", "F1")]
        assert (third.op, third.version) == ("delete", 3)
        assert third.deleted_at is not None

    def test_physical_delete_is_captured_as_a_deletion(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        shaped.hard_delete("customer", "C1")
        entry = latest(entries(shaped.engine))[("customer", "C1")]
        assert entry.op == "delete" and entry.deleted_at is not None

    def test_the_last_entry_of_every_entity_carries_its_final_state(self, shaped: Shaped) -> None:
        for kind in ALL_TYPES:
            shaped.insert(kind, f"{kind}-1")
            shaped.save(kind, f"{kind}-1")
            shaped.save(kind, f"{kind}-1")
        final = latest(entries(shaped.engine))
        for kind in ALL_TYPES:
            assert final[(kind, f"{kind}-1")].version == shaped.db_version(kind, f"{kind}-1") == 3

    def test_one_transaction_with_several_saves_is_consistent(self, shaped: Shaped) -> None:
        with shaped.engine.begin() as conn:
            shaped.insert("quote", "D1", conn=conn)
            shaped.save("quote", "D1", conn=conn)
            shaped.save("quote", "D1", conn=conn)
        mine = [e for e in entries(shaped.engine) if e.entity_id == "D1"]
        assert mine[-1].version == 3 and mine[-1].op == "upsert"
        if shaped.dialect == "postgresql":  # PostgreSQL : une seule entrée, l'état final
            assert len(mine) == 1

    def test_child_rows_changed_with_the_parent_are_represented_by_the_parent(self, shaped: Shaped) -> None:
        """Comme les services Ventes : lignes réécrites ET version du parent incrémentée."""
        shaped.insert("invoice", "F1")
        before = latest(entries(shaped.engine))[("invoice", "F1")]
        with shaped.engine.begin() as conn:
            conn.execute(text("DELETE FROM ventes_invoice_lines WHERE invoice_id = 'F1'"))
            conn.execute(text("INSERT INTO ventes_invoice_lines VALUES ('F1', 1, 'a'), ('F1', 2, 'b')"))
            shaped.save("invoice", "F1", conn=conn)
        after = latest(entries(shaped.engine))[("invoice", "F1")]
        assert after.seq > before.seq and after.version == 2

    def test_a_change_of_unrelated_table_adds_nothing(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        count = len(entries(shaped.engine))
        with shaped.engine.begin() as conn:
            conn.execute(text("INSERT INTO ventes_invoice_lines VALUES ('F1', 1, 'a')"))
        assert len(entries(shaped.engine)) == count

    def test_entries_follow_the_order_of_successive_writes(self, shaped: Shaped) -> None:
        for number in range(5):
            shaped.insert("customer", f"C{number}")
        seqs = [e.seq for e in entries(shaped.engine, ["customer"])]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
        assert [e.entity_id for e in entries(shaped.engine, ["customer"])] == [f"C{n}" for n in range(5)]


# -- 2, 3 : atomicité ------------------------------------------------------------------------------------------
class TestAtomicity:
    def test_a_rollback_cancels_the_journal_entry_too(self, shaped: Shaped) -> None:
        shaped.insert("customer", "KEEP")
        before = entries(shaped.engine)
        with pytest.raises(RuntimeError, match="boom"), shaped.engine.begin() as conn:
            shaped.insert("customer", "GONE", conn=conn)
            shaped.save("customer", "KEEP", conn=conn)
            raise RuntimeError("boom")
        assert entries(shaped.engine) == before
        assert shaped.db_version("customer", "GONE") is None and shaped.db_version("customer", "KEEP") == 1

    def test_a_savepoint_rollback_drops_only_its_own_changes(self, shaped: Shaped) -> None:
        with shaped.engine.begin() as conn:
            shaped.insert("customer", "A", conn=conn)
            savepoint = conn.begin_nested()
            shaped.insert("customer", "B", conn=conn)
            savepoint.rollback()
        ids = {e.entity_id for e in entries(shaped.engine)}
        assert ids == {"A"}

    def test_a_failing_journal_cancels_the_business_write(self, shaped: Shaped) -> None:
        """Échec du journal (ici : ligne de tête détruite) => l'écriture métier échoue, rien n'est gardé."""
        with shaped.engine.begin() as conn:
            conn.execute(text("DELETE FROM plateforme_changes_tete"))
        with pytest.raises(DBAPIError):
            shaped.insert("customer", "C9")
        assert shaped.db_version("customer", "C9") is None

    def test_the_journal_refuses_update_and_delete_outside_compaction(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        for sql in ("UPDATE plateforme_changes SET version = 99", "DELETE FROM plateforme_changes"):
            with pytest.raises(DBAPIError), shaped.engine.begin() as conn:
                conn.execute(text(sql))
        assert len(entries(shaped.engine)) == 1

    def test_the_compaction_flag_is_not_visible_to_other_sessions(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        with shaped.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM plateforme_changes_compactage")).scalar_one() == 0


# -- 11 : installation et amorçage -----------------------------------------------------------------------------
class TestInstallAndBackfill:
    def _seed(self, shaped: Shaped) -> None:
        for number in range(3):
            shaped.insert("customer", f"C{number}")
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)

    def test_install_creates_one_entry_per_existing_row_once(self, bare: Shaped) -> None:
        self._seed(bare)
        first = install_change_tracking(bare.engine)
        assert {r.entity_type: r.status for r in first} == dict.fromkeys(TABLES, "installed")
        assert next(r for r in first if r.entity_type == "customer").backfilled == 3
        snapshot = entries(bare.engine)
        assert len(snapshot) == 4  # 3 clients + 1 facture : une entrée par ligne
        final = latest(snapshot)
        assert final[("invoice", "F1")].op == "delete" and final[("customer", "C0")].version == 1
        for _ in range(3):  # relancer ne duplique rien
            again = install_change_tracking(bare.engine)
            assert {r.status for r in again} == {"already"}
        assert entries(bare.engine) == snapshot
        assert tracked_types(bare.engine) == set(TABLES)

    def test_writes_after_install_follow_the_backfill(self, bare: Shaped) -> None:
        self._seed(bare)
        install_change_tracking(bare.engine)
        bare.save("customer", "C0")
        assert latest(entries(bare.engine))[("customer", "C0")].version == 2

    def test_a_table_not_installed_yet_is_skipped_then_taken_later(self, bare: Shaped) -> None:
        with bare.engine.begin() as conn:
            conn.execute(text("DROP TABLE ventes_orders"))
        results = {r.entity_type: r.status for r in install_change_tracking(bare.engine)}
        assert results["order"] == "skipped" and results["customer"] == "installed"
        assert "order" not in tracked_types(bare.engine)
        assert pending_tracking(bare.engine) == []
        with bare.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE ventes_orders (id VARCHAR(64) PRIMARY KEY, name VARCHAR(50), "
                    "version INTEGER NOT NULL DEFAULT 1, updated_at DATETIME NOT NULL, deleted_at DATETIME)"
                    if bare.dialect == "sqlite"
                    else "CREATE TABLE ventes_orders (id VARCHAR(64) PRIMARY KEY, name VARCHAR(50), "
                    "version INTEGER NOT NULL DEFAULT 1, updated_at TIMESTAMPTZ NOT NULL, "
                    "deleted_at TIMESTAMPTZ)"
                )
            )
        assert pending_tracking(bare.engine) == ["order"]
        again = {r.entity_type: r.status for r in install_change_tracking(bare.engine)}
        assert again["order"] == "installed" and again["customer"] == "already"

    def test_a_failure_leaves_nothing_half_installed_and_the_rerun_resumes(self, bare: Shaped) -> None:
        self._seed(bare)
        with bare.engine.begin() as conn:  # « payment » perd une colonne de synchronisation
            conn.execute(text("ALTER TABLE ventes_payments DROP COLUMN version"))
        with pytest.raises(ChangesError) as info:
            install_change_tracking(bare.engine)
        assert info.value.code == "changes_tracking_invalid"
        done = tracked_types(bare.engine)
        assert "payment" not in done  # rien de demi-installé pour l'entité en échec
        with bare.engine.begin() as conn:
            conn.execute(text("ALTER TABLE ventes_payments ADD COLUMN version INTEGER NOT NULL DEFAULT 1"))
        results = {r.entity_type: r.status for r in install_change_tracking(bare.engine)}
        assert results["payment"] == "installed"
        assert all(results[t] in ("already", "installed") for t in TABLES)
        assert len([e for e in entries(bare.engine) if e.entity_type == "customer"]) == 3  # pas de doublon

    def test_pending_tracking_reports_untracked_tables(self, bare: Shaped) -> None:
        assert set(pending_tracking(bare.engine)) == set(TABLES)
        install_change_tracking(bare.engine)
        assert pending_tracking(bare.engine) == []

    def test_concurrent_installers_end_with_one_consistent_result(self, shaped_pg: Shaped) -> None:
        eng = shaped_pg.engine
        with eng.begin() as conn:  # repartir d'une base sans suivi
            for table in TABLES.values():
                conn.execute(text(f"DROP TRIGGER IF EXISTS plateforme_chg_{table[len('ventes_'):-1]} ON {table}"))
            conn.execute(text("DELETE FROM plateforme_changes_suivi"))
        for number in range(20):
            shaped_pg.insert("customer", f"X{number}")
        statuses: list[dict[str, str]] = []
        errors: list[BaseException] = []

        def run() -> None:
            try:
                statuses.append({r.entity_type: r.status for r in install_change_tracking(eng)})
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=run) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors
        installed = [s["customer"] for s in statuses]
        assert installed.count("installed") == 1 and installed.count("already") == 3
        assert len([e for e in entries(eng) if e.entity_type == "customer"]) == 20


def _cancel() -> None:
    raise RuntimeError("annulée")


# -- 7, 6 : ordre et concurrence réelle (PostgreSQL) -----------------------------------------------------------
class TestOrderingAndConcurrency:
    def test_seq_order_is_commit_order_not_start_order(self, shaped_pg: Shaped) -> None:
        """A commence AVANT B mais valide APRÈS : l'entrée de B doit précéder celle de A."""
        for row in ("A", "B"):
            shaped_pg.insert("customer", row)
        base = len(entries(shaped_pg.engine))
        a_wrote, b_done, release = threading.Event(), threading.Event(), threading.Event()

        def writer_a() -> None:
            with shaped_pg.engine.begin() as conn:
                shaped_pg.save("customer", "A", conn=conn)
                a_wrote.set()
                release.wait(10)

        def writer_b() -> None:
            a_wrote.wait(10)
            shaped_pg.save("customer", "B")
            b_done.set()

        thread_a, thread_b = threading.Thread(target=writer_a), threading.Thread(target=writer_b)
        thread_a.start()
        thread_b.start()
        try:
            assert b_done.wait(10)
            # B est validé, A ne l'est pas : A reste invisible (jamais « sauté » par un curseur déjà avancé)
            visible = entries(shaped_pg.engine)[base:]
            assert [e.entity_id for e in visible] == ["B"]
        finally:
            release.set()  # toujours libérer A, même si une assertion échoue (sinon le nettoyage se bloque)
            thread_a.join()
            thread_b.join()
        final = entries(shaped_pg.engine)[base:]
        assert [e.entity_id for e in final] == ["B", "A"]

    def test_concurrent_writers_lose_nothing_and_a_reader_never_skips(self, shaped_pg: Shaped) -> None:
        import random

        rows = [f"R{n}" for n in range(10)]
        for row in rows:
            shaped_pg.insert("customer", row)
            shaped_pg.insert("invoice", row)
        stop = threading.Event()
        errors: list[BaseException] = []
        committed: list[int] = []

        def writer(seed: int) -> None:
            rnd = random.Random(seed)
            for _ in range(25):
                picked = sorted(rnd.sample(rows, 2))  # ordre de verrouillage cohérent (pas d'interblocage métier)
                try:
                    with shaped_pg.engine.begin() as conn:
                        shaped_pg.save("customer", picked[0], conn=conn)
                        shaped_pg.save("invoice", picked[1], conn=conn)
                    committed.append(1)
                except BaseException as exc:
                    errors.append(exc)

        seen: list[Any] = []
        position = [0]

        def reader() -> None:
            while not stop.is_set():
                page = read_changes(shaped_pg.engine, after=position[0], types=ALL_TYPES, limit=7)
                seen.extend(page.entries)
                position[0] = page.next_seq

        poller = threading.Thread(target=reader)
        poller.start()
        writers = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
        for thread in writers:
            thread.start()
        for thread in writers:
            thread.join()
        stop.set()
        poller.join()
        tail = read_changes(shaped_pg.engine, after=position[0], types=ALL_TYPES, limit=10_000)
        seen.extend(tail.entries)
        assert not errors and len(committed) == 150
        seqs = [e.seq for e in seen]
        assert seqs == sorted(set(seqs)), "ordre strict, aucun doublon servi"
        assert seqs == list(range(1, tail.head + 1)), "aucune entrée sautée (aucun rollback dans ce scénario)"
        final = latest(seen)
        for kind in ("customer", "invoice"):
            for row in rows:
                assert final[(kind, row)].version == shaped_pg.db_version(kind, row)

    def test_rollbacks_leave_no_entry_and_valid_ones_stay_ordered(self, shaped_pg: Shaped) -> None:
        """Après des rollbacks, on ne vérifie PAS des seq consécutifs : ni perte, ni doublon, ordre conservé."""
        shaped_pg.insert("customer", "K")
        for number in range(6):
            try:
                with shaped_pg.engine.begin() as conn:
                    shaped_pg.save("customer", "K", conn=conn)
                    if number % 2:
                        _cancel()
            except RuntimeError:
                pass
        mine = [e for e in entries(shaped_pg.engine) if e.entity_id == "K"]
        assert [e.version for e in mine] == [1, 2, 3, 4]
        assert [e.seq for e in mine] == sorted({e.seq for e in mine})


# -- 12, 13 : compactage ---------------------------------------------------------------------------------------
class TestCompaction:
    def test_superseded_entries_go_but_the_latest_of_each_entity_stays(self, shaped: Shaped) -> None:
        for kind in ("customer", "invoice"):
            shaped.insert(kind, "E1")
            shaped.save(kind, "E1")
            shaped.save(kind, "E1")
        expected = {key: entry.version for key, entry in latest(entries(shaped.engine)).items()}
        report = compact_changes(shaped.engine, retention=timedelta(days=90))
        kept = entries(shaped.engine)
        assert {(e.entity_type, e.entity_id): e.version for e in kept} == expected
        assert len(kept) == len(expected) == report.remaining
        assert report.horizon == 0 and report.entities_purged == 0  # pas de purge de marqueur : horizon intact

    def test_a_young_tombstone_is_kept(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        report = compact_changes(shaped.engine, retention=timedelta(days=90))
        assert report.entities_purged == 0 and report.horizon == 0
        assert latest(entries(shaped.engine))[("invoice", "F1")].op == "delete"

    def test_an_old_tombstone_is_purged_and_raises_the_horizon(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        shaped.insert("customer", "C1")
        shaped.save("invoice", "F1", delete=True)
        tombstone = latest(entries(shaped.engine))[("invoice", "F1")].seq
        report = compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE)
        assert report.entities_purged == 1 and report.horizon == tombstone
        assert [(e.entity_type, e.entity_id) for e in entries(shaped.engine)] == [("customer", "C1")]

    def test_the_horizon_never_goes_down_and_survives_new_writes(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        first = compact_changes(shaped.engine, retention=timedelta(0), now=FUTURE)
        shaped.insert("customer", "C1")
        second = compact_changes(shaped.engine, retention=timedelta(days=90))
        assert second.horizon == first.horizon > 0

    def test_a_client_that_kept_up_is_unaffected_by_compaction_of_intermediate_entries(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        cursor = read_changes(shaped.engine, after=0, types=ALL_TYPES, limit=50).next_seq
        shaped.save("customer", "C1")
        shaped.save("customer", "C1")
        compact_changes(shaped.engine, retention=timedelta(days=90))
        page = read_changes(shaped.engine, after=cursor, types=ALL_TYPES, limit=50)
        assert page.horizon <= cursor  # son curseur reste valable
        assert [e.version for e in page.entries] == [3]  # il reçoit l'état courant

    def test_negative_retention_is_refused(self, shaped: Shaped) -> None:
        with pytest.raises(ChangesError):
            compact_changes(shaped.engine, retention=timedelta(days=-1))

    def test_compaction_is_blocked_for_everyone_else_afterwards(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        shaped.save("customer", "C1")
        compact_changes(shaped.engine, retention=timedelta(days=90))
        with pytest.raises(DBAPIError), shaped.engine.begin() as conn:
            conn.execute(text("DELETE FROM plateforme_changes"))

    def test_concurrent_compactions_and_writes_stay_consistent(self, shaped_pg: Shaped) -> None:
        for n in range(5):
            shaped_pg.insert("customer", f"C{n}")
        errors: list[BaseException] = []

        def writer() -> None:
            try:
                for n in range(30):
                    shaped_pg.save("customer", f"C{n % 5}")
            except BaseException as exc:
                errors.append(exc)

        def compactor() -> None:
            try:
                for _ in range(10):
                    compact_changes(shaped_pg.engine, retention=timedelta(days=90))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer), threading.Thread(target=compactor), threading.Thread(target=compactor)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors
        final = latest(entries(shaped_pg.engine))
        for n in range(5):
            assert final[("customer", f"C{n}")].version == shaped_pg.db_version("customer", f"C{n}")


# -- validité d'un curseur après compactage (génération de purge) ------------------------------------------------
class TestCursorValidity:
    def _page(self, shaped: Shaped, after: int, limit: int = 50) -> Any:
        return read_changes(shaped.engine, after=after, types=ALL_TYPES, limit=limit)

    def test_generation_moves_only_when_a_tombstone_is_purged(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        shaped.save("customer", "C1")
        assert compact_changes(shaped.engine, retention=timedelta(days=90)).purges == 0  # remplacées seulement
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        assert compact_changes(shaped.engine, retention=timedelta(days=90)).purges == 0  # marqueur trop jeune
        assert compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE).purges == 1
        assert compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE).purges == 1  # rien de plus

    def test_a_cursor_issued_before_a_purge_is_expired_when_behind_the_horizon(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        old = self._page(shaped, 0)
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE)
        page = self._page(shaped, old.next_seq)
        assert stale_reason(after=old.next_seq, generation=old.generation, page=page) == "horizon"

    def test_a_cursor_already_past_the_purged_tombstone_stays_valid(self, shaped: Shaped) -> None:
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        seen = self._page(shaped, 0)  # le client a reçu le marqueur
        compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE)
        page = self._page(shaped, seen.next_seq)
        assert stale_reason(after=seen.next_seq, generation=seen.generation, page=page) is None

    def test_a_full_replay_started_after_a_purge_can_be_completed_page_by_page(self, shaped: Shaped) -> None:
        """Régression : les entités vivantes gardent d'anciens seq, inférieurs à l'horizon après une purge."""
        for n in range(4):
            shaped.insert("customer", f"C{n}")  # seq 1..4 (vivants)
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)  # marqueur : seq plus élevé
        compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE)
        ids: list[str] = []
        cursor, generation = 0, None
        for _ in range(10):
            page = self._page(shaped, cursor, limit=1)
            if generation is not None:  # un curseur de cette synchronisation est jugé à chaque page
                assert stale_reason(after=cursor, generation=generation, page=page) is None
            ids.extend(e.entity_id for e in page.entries)
            cursor, generation = page.next_seq, page.generation
            if not page.has_more:
                break
        assert ids == ["C0", "C1", "C2", "C3"]
        assert cursor == page.head

    def test_a_purge_during_a_replay_expires_it(self, shaped: Shaped) -> None:
        for n in range(3):
            shaped.insert("customer", f"C{n}")
        first = self._page(shaped, 0, limit=1)
        shaped.insert("invoice", "F1")
        shaped.save("invoice", "F1", delete=True)
        compact_changes(shaped.engine, retention=timedelta(days=90), now=FUTURE)
        page = self._page(shaped, first.next_seq, limit=1)
        assert stale_reason(after=first.next_seq, generation=first.generation, page=page) == "horizon"

    def test_a_cursor_ahead_of_the_journal_is_stale(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        page = self._page(shaped, 0)
        assert stale_reason(after=page.head + 5, generation=0, page=page) == "ahead"
        assert stale_reason(after=0, generation=page.generation_end + 1, page=page) == "ahead"


# -- lecture ---------------------------------------------------------------------------------------------------
class TestRead:
    def test_pagination_walks_every_entry_once(self, shaped: Shaped) -> None:
        for n in range(7):
            shaped.insert("customer", f"C{n}")
        collected, cursor, pages = [], 0, 0
        while True:
            page = read_changes(shaped.engine, after=cursor, types=ALL_TYPES, limit=3)
            collected.extend(page.entries)
            cursor, pages = page.next_seq, pages + 1
            if not page.has_more:
                break
        assert pages == 3 and [e.entity_id for e in collected] == [f"C{n}" for n in range(7)]
        assert cursor == page.head  # client à jour : le curseur est la tête

    def test_resuming_after_an_interruption_loses_nothing(self, shaped: Shaped) -> None:
        for n in range(4):
            shaped.insert("customer", f"C{n}")
        first = read_changes(shaped.engine, after=0, types=ALL_TYPES, limit=2)
        for n in range(4, 6):  # des changements arrivent pendant que le client est coupé
            shaped.insert("customer", f"C{n}")
        rest = read_changes(shaped.engine, after=first.next_seq, types=ALL_TYPES, limit=50)
        ids = [e.entity_id for e in (*first.entries, *rest.entries)]
        assert ids == [f"C{n}" for n in range(6)]
        replay = read_changes(shaped.engine, after=first.next_seq, types=ALL_TYPES, limit=50)
        assert replay.entries == rest.entries  # relire la même page redonne le même contenu

    def test_hidden_types_are_never_returned_and_do_not_block_the_cursor(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        shaped.insert("invoice", "F1")
        page = read_changes(shaped.engine, after=0, types=["customer"], limit=50)
        assert [e.entity_type for e in page.entries] == ["customer"]
        assert page.next_seq == page.head
        assert read_changes(shaped.engine, after=0, types=[], limit=50).entries == ()

    def test_timestamps_are_utc_datetimes(self, shaped: Shaped) -> None:
        shaped.insert("customer", "C1")
        entry = entries(shaped.engine)[0]
        assert entry.updated_at.tzinfo is not None and entry.updated_at.utcoffset() == timedelta(0)

    def test_an_empty_journal_gives_an_empty_page(self, shaped: Shaped) -> None:
        page = read_changes(shaped.engine, after=0, types=ALL_TYPES, limit=10)
        assert (page.entries, page.has_more, page.head, page.horizon) == ((), False, 0, 0)

    def test_reading_without_the_schema_fails_explicitly(self, tmp_path: Any) -> None:
        from sqlalchemy import create_engine

        engine = create_engine(f"sqlite:///{tmp_path / 'vide.db'}")
        with pytest.raises(Exception, match="plateforme_changes"):
            read_changes(engine, after=0, types=ALL_TYPES, limit=5)
        engine.dispose()

    def test_two_companies_are_strictly_isolated(self, tmp_path: Any) -> None:
        from tests.plateforme.d7_world import _sqlite_engine

        one = make_shaped(_sqlite_engine(tmp_path / "a.db"))
        two = make_shaped(_sqlite_engine(tmp_path / "b.db"))
        one.insert("customer", "ONLY-A")
        two.insert("customer", "ONLY-B")
        assert [e.entity_id for e in entries(one.engine)] == ["ONLY-A"]
        assert [e.entity_id for e in entries(two.engine)] == ["ONLY-B"]


# -- convergence : un client simulé rejoue le flux et retrouve l'état exact du serveur ---------------------------
class SimulatedClient:
    """Client hors ligne : applique les entrées DANS L'ORDRE, relit l'entité (pointeur) et déduplique par version."""

    def __init__(self, shaped: Shaped) -> None:
        self.shaped = shaped
        self.cursor = 0
        self.state: dict[tuple[str, str], int] = {}

    def _apply(self, entry: Any) -> None:
        key = (entry.entity_type, entry.entity_id)
        if entry.op == "delete":
            self.state.pop(key, None)
            return
        with self.shaped.engine.connect() as conn:  # « GET /customers/{id} » : l'état courant de l'entité
            row = conn.execute(
                text(f"SELECT version, deleted_at FROM {TABLES[entry.entity_type]} WHERE id = :i"),
                {"i": entry.entity_id},
            ).first()
        if row is None or row.deleted_at is not None:
            self.state.pop(key, None)  # supprimée depuis : l'entrée de suppression suivante le confirmera
        elif self.state.get(key, 0) <= int(row.version):
            self.state[key] = int(row.version)

    def sync(self, *, pages: int | None = None, replay_last_page: bool = False) -> None:
        done = 0
        while pages is None or done < pages:
            page = read_changes(self.shaped.engine, after=self.cursor, types=ALL_TYPES, limit=4)
            for entry in page.entries:
                self._apply(entry)
            if replay_last_page:  # même page reçue deux fois (réponse perdue puis redemandée)
                for entry in page.entries:
                    self._apply(entry)
            self.cursor = page.next_seq
            done += 1
            if not page.has_more:
                return

    def server_state(self) -> dict[tuple[str, str], int]:
        out: dict[tuple[str, str], int] = {}
        with self.shaped.engine.connect() as conn:
            for kind, table in TABLES.items():
                for row in conn.execute(text(f"SELECT id, version FROM {table} WHERE deleted_at IS NULL")):
                    out[(kind, row.id)] = int(row.version)
        return out


class TestConvergence:
    @pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
    def test_a_client_replaying_the_feed_gets_the_exact_server_state(self, shaped: Shaped, seed: int) -> None:
        import random

        rnd = random.Random(seed)
        client = SimulatedClient(shaped)
        live: list[tuple[str, str]] = []
        counter = 0
        for step in range(120):
            action = rnd.random()
            if action < 0.4 or not live:
                counter += 1
                kind = rnd.choice(ALL_TYPES)
                shaped.insert(kind, f"{kind[0]}{counter}")
                live.append((kind, f"{kind[0]}{counter}"))
            elif action < 0.75:
                kind, row_id = rnd.choice(live)
                shaped.save(kind, row_id)
            elif action < 0.9:
                kind, row_id = live.pop(rnd.randrange(len(live)))
                shaped.save(kind, row_id, delete=True)
            else:
                kind, row_id = live.pop(rnd.randrange(len(live)))
                shaped.hard_delete(kind, row_id)
            if step % 17 == 0:  # synchronisations partielles, coupures et pages rejouées
                client.sync(pages=rnd.choice([1, 2]), replay_last_page=rnd.random() < 0.5)
            if step % 41 == 0:
                compact_changes(shaped.engine, retention=timedelta(days=90))  # sans purge de marqueur
        client.sync(replay_last_page=True)
        assert client.state == client.server_state()
        fresh = SimulatedClient(shaped)  # un nouveau client, depuis zéro
        fresh.sync()
        assert fresh.state == fresh.server_state() == client.server_state()

    def test_replaying_a_whole_feed_twice_changes_nothing(self, shaped: Shaped) -> None:
        for n in range(6):
            shaped.insert("customer", f"C{n}")
        shaped.save("customer", "C1")
        shaped.save("customer", "C2", delete=True)
        client = SimulatedClient(shaped)
        client.sync()
        before = dict(client.state)
        client.cursor = 0
        client.sync()
        assert client.state == before == client.server_state()


# -- schéma -------------------------------------------------------------------------------------------------------
class TestSchema:
    def test_apply_schema_is_additive_and_idempotent(self, shaped: Shaped) -> None:
        from vorpal.plateforme.audit.schema import apply_schema

        assert apply_schema(shaped.engine) == 5 and apply_schema(shaped.engine) == 5
        names = set(inspect(shaped.engine).get_table_names())
        assert {"plateforme_audit", "plateforme_evenements", "plateforme_changes", "plateforme_changes_tete"} <= names

    def test_the_audit_tables_of_version_one_are_untouched(self, shaped: Shaped) -> None:
        with shaped.engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM plateforme_audit_tete")).scalar_one() == 1


# -- intégration : le VRAI module Ventes ----------------------------------------------------------------------------
class TestWithRealVentes:
    def test_all_five_registered_tables_exist_with_the_sync_columns(self, ventes: Any) -> None:
        """Le mapping du registre correspond aux vrais modèles : tables et colonnes présentes, suivi installé."""
        sales = {e.entity_type: e.table for e in load_entities() if e.module == "ventes"}  # Achats absent ici
        names = set(inspect(ventes.engine).get_table_names())
        assert set(sales.values()) <= names
        for table in sales.values():
            columns = {c["name"] for c in inspect(ventes.engine).get_columns(table)}
            assert {"id", "version", "updated_at", "deleted_at"} <= columns
        assert tracked_types(ventes.engine) == set(sales)

    def test_customer_service_writes_are_journalised(self, ventes: Any) -> None:
        customer_id = ventes.customer("Acme")
        created = latest(entries(ventes.engine))[("customer", customer_id)]
        assert created.op == "upsert" and created.version == 1
        ventes.cs.update_customer(ventes.actor, customer_id, name="Acme 2")
        updated = latest(entries(ventes.engine))[("customer", customer_id)]
        with ventes.engine.connect() as conn:
            stored = conn.execute(
                text("SELECT version FROM ventes_customers WHERE id = :i"), {"i": customer_id}
            ).scalar_one()
        assert updated.version == stored > 1
        assert updated.seq > created.seq

    def test_a_failed_service_call_leaves_no_entry(self, ventes: Any) -> None:
        ventes.customer("Acme")
        before = entries(ventes.engine)
        with pytest.raises(VorpalError):  # client inconnu : erreur métier, rien n'est écrit
            ventes.cs.update_customer(ventes.actor, "INCONNU", name="x")
        assert entries(ventes.engine) == before

    def test_draft_invoice_creation_and_logical_deletion(self, ventes: Any) -> None:
        customer_id = ventes.customer()
        invoice_id = ventes.draft(customer_id)
        created = latest(entries(ventes.engine))[("invoice", invoice_id)]
        assert created.op == "upsert"
        ventes.inv.delete_draft(ventes.actor, invoice_id)
        gone = latest(entries(ventes.engine))[("invoice", invoice_id)]
        assert gone.op == "delete" and gone.deleted_at is not None and gone.seq > created.seq

    def test_payment_creation_and_cancellation(self, ventes: Any) -> None:
        customer_id = ventes.customer()
        payment_id = ventes.pay(customer_id)
        first = latest(entries(ventes.engine))[("payment", payment_id)]
        ventes.classic.cancel_payment(ventes.actor, payment_id)
        second = latest(entries(ventes.engine))[("payment", payment_id)]
        assert second.seq > first.seq and second.version > first.version

    def test_every_entry_of_a_real_session_ends_on_the_final_database_version(self, ventes: Any) -> None:
        customer_id = ventes.customer()
        ventes.draft(customer_id)
        ventes.pay(customer_id)
        final = latest(entries(ventes.engine))
        for (kind, row_id), entry in final.items():
            with ventes.engine.connect() as conn:
                version = conn.execute(
                    text(f"SELECT version FROM {TABLES[kind]} WHERE id = :i"), {"i": row_id}
                ).scalar_one()
            assert entry.version == version, (kind, row_id)

    def test_backfill_of_data_created_before_the_tracking(self, tmp_path: Any, request: pytest.FixtureRequest) -> None:
        """Des données Ventes antérieures à D7 sont amorcées, une fois, sans doublon."""
        from tests.plateforme.d7_world import _sqlite_engine
        from tests.ventes.d3_world import start_world
        from vorpal.plateforme.audit.schema import apply_schema

        engine = _sqlite_engine(tmp_path / "legacy.db")
        apply_schema(engine)
        world = start_world(engine, "sqlite")
        customer_id = world.customer("Ancien")
        invoice_id = world.draft(customer_id)  # écrits SANS suivi (avant D7)
        assert entries(engine) == []
        install_change_tracking(engine)
        install_change_tracking(engine)
        final = latest(entries(engine))
        assert {("customer", customer_id), ("invoice", invoice_id)} <= set(final)
        assert len(entries(engine)) == len(final)  # un seul passage d'amorçage
        engine.dispose()
