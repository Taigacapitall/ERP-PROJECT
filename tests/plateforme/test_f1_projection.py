"""F1 : cadre de projection, sur SQLite et PostgreSQL (fixture ``engine`` = base d'UNE entreprise)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Connection, Engine

from tests.plateforme.f1_helpers import FakeProjector, delete_doc, make_tenant, save_doc, save_pay
from vorpal.plateforme.audit.changes import compact_changes
from vorpal.plateforme.dashboard.contract import (
    Contribution,
    EntityKey,
    ProjectorRegistry,
    Snapshot,
    reference_day,
)
from vorpal.plateforme.dashboard.projector import ChangeRef, ProjectionError, ProjectionRunner
from vorpal.plateforme.dashboard.schema import Aggregate

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def tenant(engine: Engine) -> Engine:
    make_tenant(engine)
    return engine


def runner(engine: Engine, version: int = 1, batch: int = 200) -> ProjectionRunner:
    return ProjectionRunner(engine, FakeProjector(version), batch_size=batch)


def totals(engine: Engine) -> dict[tuple[str, str, str], tuple[Decimal, int]]:
    with engine.connect() as conn:
        rows = conn.execute(select(Aggregate.__table__)).all()
    return {(r.mesure, str(r.jour), r.devise): (r.montant, r.nombre) for r in rows}


def sales(engine: Engine, currency: str = "USD") -> Decimal:
    return sum((v[0] for k, v in totals(engine).items() if k[0] == "sales" and k[2] == currency), Decimal(0))


def scenario(engine: Engine, run: ProjectionRunner) -> None:
    for i in range(12):
        save_doc(engine, f"d{i}", f"{i + 1}.1234", "USD" if i % 3 else "CDF", f"2026-12-0{1 + i % 4}")
    run.run()
    save_doc(engine, "d1", "100.0000", "CDF", "2026-12-09")  # montant, devise et jour changent
    delete_doc(engine, "d2")
    save_pay(engine, "p1", "d3", "2")
    run.run()
    save_pay(engine, "p1", "d4", "3")  # le paiement change de facture : d3 ET d4 recalculées
    run.run()


def test_incremental_equals_rebuild(tenant: Engine) -> None:
    run = runner(tenant, batch=3)
    scenario(tenant, run)
    incremental = totals(tenant)
    assert incremental and run.status().lag == 0
    run.rebuild()
    assert totals(tenant) == incremental
    assert incremental[("receivable.open", "2026-12-04", "CDF")][1] >= 1


def test_amounts_are_exact_and_currencies_never_mixed(tenant: Engine) -> None:
    for i in range(3):
        save_doc(tenant, f"a{i}", "0.1000")
    save_doc(tenant, "big", "123456789012.3456", "CDF")
    runner(tenant).run()
    assert sales(tenant) == Decimal("0.3000")
    assert sales(tenant, "CDF") == Decimal("123456789012.3456")


def test_replayed_event_has_one_effect(tenant: Engine) -> None:
    run = runner(tenant)
    run.run()
    save_doc(tenant, "a", "10")
    ref = ChangeRef("d7:1", 1, EntityKey("f1doc", "a"))
    assert run.deliver([ref, ref]) == 1
    assert run.deliver([ref]) == 0
    run.run()
    assert sales(tenant) == Decimal("10")


def test_out_of_order_delivery(tenant: Engine) -> None:
    run = runner(tenant)
    run.run()
    save_doc(tenant, "a", "10")
    save_doc(tenant, "a", "25")
    save_doc(tenant, "b", "5")
    refs = [ChangeRef(f"e{n}", n, EntityKey("f1doc", d)) for n, d in ((3, "b"), (2, "a"), (1, "a"))]
    assert run.deliver(refs) == 3
    assert sales(tenant) == Decimal("30")


def test_delivery_refused_before_first_build(tenant: Engine) -> None:
    with pytest.raises(ProjectionError):
        runner(tenant).deliver([])


def test_deletion_removes_the_row(tenant: Engine) -> None:
    run = runner(tenant)
    save_doc(tenant, "a", "10")
    run.run()
    delete_doc(tenant, "a")
    run.run()
    assert totals(tenant) == {}


def test_new_version_forces_rebuild_and_old_code_is_refused(tenant: Engine) -> None:
    save_doc(tenant, "a", "10")
    assert runner(tenant).run().rebuilt
    assert not runner(tenant).run().rebuilt
    assert runner(tenant, version=2).run().rebuilt
    with pytest.raises(ProjectionError):
        runner(tenant).run()


def test_purged_deletion_forces_rebuild(tenant: Engine) -> None:
    run = runner(tenant)
    save_doc(tenant, "a", "10")
    save_doc(tenant, "b", "1")
    run.run()
    delete_doc(tenant, "a")
    compact_changes(tenant, retention=__import__("datetime").timedelta(0), now=datetime(2100, 1, 1, tzinfo=UTC))
    assert run.run().rebuilt
    assert sales(tenant) == Decimal("1")


def test_unreadable_entity_is_set_aside_and_reported(tenant: Engine) -> None:
    run = runner(tenant)
    save_doc(tenant, "good", "10")
    save_doc(tenant, "bad", "5")
    run.run()
    save_doc(tenant, "bad", "pas-un-nombre")
    save_doc(tenant, "other", "2")
    run.run()
    status = run.status()
    assert (status.rejects, status.lag) == (1, 0)
    assert sales(tenant) == Decimal("12")  # l'ancienne contribution est retirée, comme en reconstruction
    run.rebuild()
    assert (run.status().rejects, sales(tenant)) == (1, Decimal("12"))
    save_doc(tenant, "bad", "5")
    run.run()
    assert (run.status().rejects, sales(tenant)) == (0, Decimal("17"))


def test_sql_error_in_projector_does_not_poison_the_batch(tenant: Engine) -> None:
    class Broken(FakeProjector):
        def compute(self, conn: Connection, key: EntityKey) -> Snapshot:
            if key.entity_id == "bad":
                conn.execute(text("SELECT colonne_absente FROM f1_docs"))
            return super().compute(conn, key)

    save_doc(tenant, "bad", "5")
    save_doc(tenant, "good", "10")
    run = ProjectionRunner(tenant, Broken())
    if tenant.dialect.name == "sqlite":  # SQLite classe cette erreur « panne » : tout échoue, rien n'est perdu
        with pytest.raises(Exception, match="colonne_absente"):
            run.run()
        return
    run.run()
    assert (run.status().rejects, sales(tenant)) == (1, Decimal("10"))


def test_stop_request_cancels_the_whole_rebuild(tenant: Engine) -> None:
    save_doc(tenant, "a", "10")
    runner(tenant).run()
    before = totals(tenant)
    save_doc(tenant, "b", "3")

    class Stop(Exception):
        pass

    seen = []

    def check() -> None:
        seen.append(1)
        if len(seen) > 1:
            raise Stop

    with pytest.raises(Stop):
        ProjectionRunner(tenant, FakeProjector(), check=check).rebuild()
    assert totals(tenant) == before


def test_two_companies_are_isolated(tmp_path: Path) -> None:
    first, second = (create_engine(f"sqlite:///{tmp_path / n}.db") for n in ("a", "b"))
    for e in (first, second):
        make_tenant(e)
    save_doc(first, "x", "10")
    save_doc(second, "x", "7")
    runner(first).run()
    runner(second).run()
    assert (sales(first), sales(second)) == (Decimal("10"), Decimal("7"))


def _spawn(engine: Engine, action: str, after: int) -> int:
    schema = "-"
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            schema = conn.execute(text("SELECT current_schema()")).scalar_one()
    return subprocess.run(
        [sys.executable, str(ROOT / "tests/plateforme/f1_crash_worker.py"),
         engine.url.render_as_string(hide_password=False), schema, action, str(after)],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=60, check=False,
    ).returncode


def test_killed_during_projection_then_resumed(tenant: Engine) -> None:
    runner(tenant).run()
    for i in range(10):
        save_doc(tenant, f"d{i}", "1")
    assert _spawn(tenant, "run", 5) == 9  # un lot de 3 validé, le second perdu
    assert sales(tenant) == Decimal("3")
    runner(tenant, batch=3).run()
    assert sales(tenant) == Decimal("10")


def test_killed_during_rebuild_keeps_the_old_state(tenant: Engine) -> None:
    for i in range(6):
        save_doc(tenant, f"d{i}", "1")
    runner(tenant).run()
    before = totals(tenant)
    assert _spawn(tenant, "rebuild", 4) == 9
    assert totals(tenant) == before
    runner(tenant).rebuild()
    assert totals(tenant) == before


def test_two_workers_compete(tenant: Engine) -> None:
    if tenant.dialect.name != "postgresql":
        pytest.skip("concurrence réelle : PostgreSQL")
    for i in range(60):
        save_doc(tenant, f"d{i}", "1")
    errors: list[BaseException] = []

    def work() -> None:
        try:
            runner(tenant, batch=4).run()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors and not any(t.is_alive() for t in threads)
    assert sales(tenant) == Decimal("60")


def test_readers_and_events_during_rebuild(tenant: Engine) -> None:
    """Pendant la reconstruction : l'ancien état reste lisible, l'écriture métier passe, rien n'est perdu."""
    if tenant.dialect.name != "postgresql":
        pytest.skip("MVCC : PostgreSQL")
    for i in range(3):
        save_doc(tenant, f"d{i}", "1")
    runner(tenant).run()
    seen: list[Decimal] = []

    class Spy(FakeProjector):
        def compute(self, conn: Connection, key: EntityKey) -> Snapshot:
            result = super().compute(conn, key)
            if self.calls == 2:
                seen.append(sales(tenant))  # autre connexion
                save_doc(tenant, "late", "100")
            return result

    run = ProjectionRunner(tenant, Spy())
    run.rebuild()
    assert seen == [Decimal("3")]
    run.run()
    assert sales(tenant) == Decimal("103")


@pytest.mark.parametrize(
    ("amount", "error"),
    [(1.5, TypeError), (Decimal("1.00001"), ValueError), (Decimal("NaN"), ValueError), (Decimal("1e16"), ValueError)],
)
def test_contribution_rejects_bad_amounts(amount: object, error: type[Exception]) -> None:
    with pytest.raises(error):
        Contribution("sales", date(2026, 1, 1), "USD", amount)  # type: ignore[arg-type]


def test_reference_day_and_registry() -> None:
    assert reference_day(datetime(2026, 12, 31, 22, 30, tzinfo=UTC)) == date(2027, 1, 1)
    with pytest.raises(ValueError):
        ProjectorRegistry([FakeProjector(), FakeProjector()])
