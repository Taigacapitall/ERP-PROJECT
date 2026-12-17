"""G2 sur PostgreSQL RÉEL : concurrence (zéro doublon), processus tué en pleine tâche (zéro perte), planificateur.

Ignorés sans `VORPAL_TEST_DATABASE_URL`. Aucun `sleep` : les attentes sont des barrières ou des lectures bloquantes.
"""

from __future__ import annotations

import collections
import select
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, text
from sqlalchemy import select as sql_select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from tests.plateforme.conftest import FakeClock, _pg_url
from tests.plateforme.g2_helpers import journal_actions
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Tache
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition, Scheduler
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.settings import JobsSettings
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

ROOT = Path(__file__).resolve().parents[2]
LEASE = timedelta(seconds=60)
WAIT = 30.0


@pytest.fixture
def pg_control() -> Iterator[tuple[Engine, str, str]]:
    url = _pg_url()
    if url is None:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=20)
    migrate.upgrade(engine)
    yield engine, url, schema
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin.dispose()


def _worker(engine: Engine, registry: HandlerRegistry, name: str) -> Worker:
    return Worker(
        control=engine, queue=TaskQueue(engine), registry=registry, tenants=None, settings=JobsSettings(),
        stop=threading.Event(), worker_id=name,
    )


def test_n_workers_m_tasks_each_task_runs_exactly_once(pg_control: tuple[Engine, str, str]) -> None:
    engine, _, _ = pg_control
    workers, tasks = 8, 80
    queue = TaskQueue(engine)
    ids = {queue.enqueue("demo", payload={"n": n}).task.id for n in range(tasks)}
    runs: collections.Counter[str] = collections.Counter()
    lock = threading.Lock()
    local = threading.local()
    barrier = threading.Barrier(workers, timeout=WAIT)

    def handler(ctx: JobContext) -> None:
        with lock:
            runs[ctx.task.id] += 1
        if not getattr(local, "met", False):  # la 1re tâche de chaque worker attend les autres : exécution RÉELLEMENT simultanée
            local.met = True
            barrier.wait()

    registry = HandlerRegistry()
    registry.register("demo", handler)
    done: list[int] = []
    errors: list[BaseException] = []

    def run(name: str) -> None:
        try:
            done.append(_worker(engine, registry, name).run(until_idle=True))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(f"w{i}",)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT * 2)
    assert errors == [] and all(not t.is_alive() for t in threads)
    assert set(runs) == ids and set(runs.values()) == {1}  # zéro perte, zéro doublon
    assert sum(done) == tasks
    with Session(engine) as s:
        rows = s.execute(sql_select(Tache.statut, Tache.tentatives)).all()
    assert set(map(tuple, rows)) == {("terminee", 1)}


def _race(workers: int, action: Callable[[], object]) -> list[BaseException]:
    """Lance ``workers`` fils qui exécutent ``action`` au même instant (barrière) ; renvoie les erreurs levées."""
    barrier = threading.Barrier(workers, timeout=WAIT)
    errors: list[BaseException] = []

    def target() -> None:
        try:
            barrier.wait()
            action()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=target) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    return errors


def test_a_single_task_is_claimed_by_exactly_one_of_many_racing_workers(pg_control: tuple[Engine, str, str]) -> None:
    engine, _, _ = pg_control
    queue = TaskQueue(engine)
    for round_ in range(15):
        made = queue.enqueue("demo", payload={"round": round_})
        winners: list[str] = []
        counter = iter(range(1000))

        def claim(winners: list[str] = winners, counter: Iterator[int] = counter) -> None:
            name = f"w{next(counter)}"
            if queue.claim(name, lease=LEASE) is not None:
                winners.append(name)

        assert _race(16, claim) == []
        assert len(winners) == 1, (round_, winners)
        task = queue.get(made.task.id)
        assert task is not None and task.verrou_par == winners[0] and task.tentatives == 1
        assert queue.complete(made.task.id, winners[0])


def test_a_worker_process_killed_mid_task_loses_nothing(pg_control: tuple[Engine, str, str]) -> None:
    engine, url, schema = pg_control
    made = TaskQueue(engine).enqueue("crash.block")
    proc = subprocess.Popen(
        [sys.executable, "-m", "tests.plateforme.g2_crash_worker", url.replace("postgresql://", "postgresql+psycopg://", 1), schema],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=ROOT,
    )
    try:
        assert proc.stdout is not None
        ready, _, _ = select.select([proc.stdout], [], [], WAIT)
        assert ready, "le worker de test n'a pas démarré : " + (proc.stderr.read() if proc.stderr else "")
        assert proc.stdout.readline().strip() == "READY"
        proc.kill()  # kill -9 en pleine tâche
        proc.wait(WAIT)
    finally:
        if proc.poll() is None:
            proc.kill()
    queue = TaskQueue(engine)
    stuck = queue.get(made.task.id)
    assert stuck is not None and stuck.statut == "en_cours" and stuck.verrou_par == "victime" and stuck.tentatives == 1

    # Avant l'expiration du bail, personne ne peut la reprendre ; après, elle est reprise et terminée.
    assert queue.claim("secours", lease=LEASE) is None
    later = TaskQueue(engine, clock=lambda: datetime.now(UTC) + timedelta(hours=1))
    registry = HandlerRegistry()
    registry.register("crash.block", lambda ctx: None)
    rescuer = Worker(
        control=engine, queue=later, registry=registry, tenants=None, settings=JobsSettings(),
        stop=threading.Event(), worker_id="secours", clock=lambda: datetime.now(UTC) + timedelta(hours=1),
    )
    assert rescuer.run(until_idle=True) == 1
    final = queue.get(made.task.id)
    assert final is not None and final.statut == "terminee" and final.tentatives == 2
    assert "jobs.task.recovered" in journal_actions(engine)


def test_racing_schedulers_deposit_one_task_per_due_date(pg_control: tuple[Engine, str, str]) -> None:
    engine, _, _ = pg_control
    clock = FakeClock()
    clock.now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    queue = TaskQueue(engine, clock=clock)
    for round_ in range(10):
        nom = f"p{round_}"
        Scheduler(engine, queue, clock=clock).sync(
            [ScheduleDefinition(nom, f"demo{round_}", "plateforme", Schedule(every=timedelta(hours=1)))]
        )
        clock.advance(hours=1)
        deposited: list[int] = []

        def tick(nom: str = nom, deposited: list[int] = deposited) -> None:
            reports = Scheduler(engine, queue, clock=clock).tick()
            deposited.append(sum(r.deposited for r in reports if r.nom == nom))

        assert _race(8, tick) == []
        assert sum(deposited) == 1, (round_, deposited)
    with Session(engine) as s:
        assert s.execute(sql_select(func.count()).select_from(Tache)).scalar_one() == 10


def test_the_company_connections_are_never_pooled() -> None:
    """Le worker ouvre les bases d'entreprise avec `strategy.connect` : NullPool, donc au plus une connexion à la fois."""
    strategy = PostgresDedicatedStrategy("postgresql+psycopg://admin:pw@127.0.0.1:5432/postgres")
    engine = strategy.connect("vorpal_acme", "pw")
    try:
        assert isinstance(engine.pool, NullPool)
    finally:
        engine.dispose()

