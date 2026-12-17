"""G2 : worker (exécution, relance, bail, arrêt propre, isolation, aucun secret). Sans `sleep`, sur SQLite et PostgreSQL."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from tests.plateforme.conftest import FakeClock
from tests.plateforme.g2_helpers import (
    journal_actions,
    journal_rows,
    make_queue,
    new_box,
    new_strategy,
)
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from tests.plateforme.test_runtime import add_light_company
from vorpal.plateforme.jobs.compose import StrategyTenantEngines
from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    PermanentTaskError,
    TaskInterrupted,
)
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition, Scheduler
from vorpal.plateforme.jobs.worker import Heartbeat, Worker
from vorpal.plateforme.settings import JobsSettings

LEASE = timedelta(seconds=60)


class CountingStrategy(SqliteFileStrategy):
    """Doublure qui compte les moteurs d'entreprise ouverts en même temps (plafond de connexions)."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory)
        self.alive = 0
        self.peak = 0

    def connect(self, name: str, password: str) -> Engine:
        engine = super().connect(name, password)
        self.alive += 1
        self.peak = max(self.peak, self.alive)

        def _closed(_engine: Engine) -> None:
            self.alive -= 1

        event.listen(engine, "engine_disposed", _closed)
        return engine


@pytest.fixture
def queue(migrated: Engine, clock: FakeClock) -> TaskQueue:
    return make_queue(migrated, clock)


@pytest.fixture
def stop() -> threading.Event:
    return threading.Event()


def build_worker(
    control: Engine,
    queue: TaskQueue,
    clock: FakeClock,
    registry: HandlerRegistry,
    stop: threading.Event,
    *,
    tenants: StrategyTenantEngines | None = None,
    scheduler: Scheduler | None = None,
    worker_id: str = "w1",
) -> Worker:
    return Worker(
        control=control, queue=queue, registry=registry, tenants=tenants, settings=JobsSettings(),
        clock=clock, scheduler=scheduler, stop=stop, worker_id=worker_id,
    )


def registry_of(**handlers: Callable[[JobContext], object]) -> HandlerRegistry:
    registry = HandlerRegistry()
    for name, fn in handlers.items():
        registry.register(name.replace("__", "."), fn)  # type: ignore[arg-type]
    return registry


def test_a_successful_task_is_completed_once(migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event) -> None:
    calls: list[str] = []
    registry = registry_of(demo=lambda ctx: calls.append(ctx.task.id))
    made = queue.enqueue("demo")
    worker = build_worker(migrated, queue, clock, registry, stop)
    assert worker.run_once() is True and worker.run_once() is False
    done = queue.get(made.task.id)
    assert calls == [made.task.id] and done is not None and done.statut == "terminee" and done.tentatives == 1


def test_a_failing_handler_is_retried_then_dies_and_the_worker_survives(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    def boom(ctx: JobContext) -> None:
        raise RuntimeError("panne")

    made = queue.enqueue("boom", max_attempts=2)
    worker = build_worker(migrated, queue, clock, registry_of(boom=boom), stop)
    assert worker.run_once() is True
    waiting = queue.get(made.task.id)
    assert waiting is not None and waiting.statut == "en_attente" and waiting.erreur == "RuntimeError: panne"
    assert worker.run_once() is False  # délai de relance pas écoulé
    clock.advance(seconds=30)
    assert worker.run_once() is True
    dead = queue.get(made.task.id)
    assert dead is not None and dead.statut == "echouee"
    assert journal_actions(migrated) == ["jobs.task.failed", "jobs.task.dead"]


def test_an_unknown_task_type_dies_at_once_with_a_clear_message(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    made = queue.enqueue("inconnu")
    build_worker(migrated, queue, clock, HandlerRegistry(), stop).run_once()
    dead = queue.get(made.task.id)
    assert dead is not None and dead.statut == "echouee" and dead.erreur is not None
    assert "inconnu" in dead.erreur


def test_a_permanent_error_is_not_retried(migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event) -> None:
    def refuse(ctx: JobContext) -> None:
        raise PermanentTaskError("entreprise suspendue", code="company_not_active")

    made = queue.enqueue("refuse")
    build_worker(migrated, queue, clock, registry_of(refuse=refuse), stop).run_once()
    task = queue.get(made.task.id)
    assert task is not None and task.statut == "echouee" and task.tentatives == 1


def test_no_secret_reaches_the_error_the_journal_or_the_payload(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    def leak(ctx: JobContext) -> None:
        raise RuntimeError("échec postgresql://vorpal_acme:S3cr3t-Pw@db/x password=S3cr3t-Pw")

    made = queue.enqueue("leak", payload={"note": "ok"})
    build_worker(migrated, queue, clock, registry_of(leak=leak), stop).run_once()
    task = queue.get(made.task.id)
    assert task is not None and task.erreur is not None
    dump = task.erreur + str(task.payload) + str([r.details for r in journal_rows(migrated, "jobs.task.failed")])
    assert "S3cr3t" not in dump


def test_the_company_comes_from_the_task_row_never_from_the_payload(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event, tmp_path: Path
) -> None:
    strategy, box = CountingStrategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    beta = add_light_company(migrated, strategy, box, "beta")  # type: ignore[arg-type]
    seen: list[str] = []
    strategy.calls.clear()  # on ne regarde que ce que fait le worker, pas l'amorçage des entreprises

    def probe(ctx: JobContext) -> None:
        with ctx.tenant_engine() as engine:
            seen.append(str(engine.url.database))

    queue.enqueue("probe", entreprise_id=acme, payload={"entreprise_id": beta, "slug": "beta"})
    worker = build_worker(
        migrated, queue, clock, registry_of(probe=probe), stop, tenants=StrategyTenantEngines(migrated, strategy, box)
    )
    assert worker.run_once() is True
    assert len(seen) == 1 and seen[0].endswith("vorpal_acme.db")
    assert [c for c in strategy.calls if c.startswith("connect:")] == ["connect:vorpal_acme"]


def test_a_platform_task_cannot_open_a_company(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event, tmp_path: Path
) -> None:
    def probe(ctx: JobContext) -> None:
        with ctx.tenant_engine():
            raise AssertionError("ne doit pas s'ouvrir")

    made = queue.enqueue("probe", payload={"entreprise_id": "x"})
    tenants = StrategyTenantEngines(migrated, new_strategy(tmp_path), new_box())
    build_worker(migrated, queue, clock, registry_of(probe=probe), stop, tenants=tenants).run_once()
    task = queue.get(made.task.id)
    assert task is not None and task.statut == "echouee" and task.erreur is not None
    assert "entreprise" in task.erreur


def test_one_company_engine_at_a_time_and_none_left_open(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event, tmp_path: Path
) -> None:
    strategy, box = CountingStrategy(tmp_path), new_box()
    ids = [add_light_company(migrated, strategy, box, slug) for slug in ("a1", "b2", "c3")]  # type: ignore[arg-type]

    def touch(ctx: JobContext) -> None:
        with ctx.tenant_engine():
            pass

    for entreprise_id in ids:
        queue.enqueue("touch", entreprise_id=entreprise_id)
    tenants = StrategyTenantEngines(migrated, strategy, box)
    worker = build_worker(migrated, queue, clock, registry_of(touch=touch), stop, tenants=tenants)
    assert worker.run(until_idle=True) == 3
    assert strategy.peak == 1 and strategy.alive == 0


def test_graceful_stop_gives_the_task_back_without_holding_a_lease(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    def long_job(ctx: JobContext) -> None:
        stop.set()  # le signal d'arrêt arrive pendant la tâche
        ctx.check_stop()
        raise AssertionError("la tâche doit s'interrompre")

    made = queue.enqueue("long_job")
    worker = build_worker(migrated, queue, clock, registry_of(long_job=long_job), stop)
    assert worker.run(until_idle=False) == 0  # interrompue : ne compte pas comme exécutée
    back = queue.get(made.task.id)
    assert back is not None and (back.statut, back.verrou_par, back.verrou_jusqu_a, back.tentatives) == (
        "en_attente", None, None, 0,
    )
    assert worker.run_once() is False  # arrêté : ne réserve plus rien
    stop.clear()
    assert queue.claim("autre", lease=LEASE) is not None  # la tâche est immédiatement reprenable


def test_a_stopped_worker_claims_nothing(migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event) -> None:
    queue.enqueue("demo")
    stop.set()
    assert build_worker(migrated, queue, clock, registry_of(demo=lambda ctx: None), stop).run(until_idle=False) == 0
    task = queue.claim("w", lease=LEASE)
    assert task is not None and task.tentatives == 1


def test_a_worker_that_lost_its_lease_does_not_overwrite_the_new_owner(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    other = make_queue(migrated, clock)
    seen: dict[str, bool] = {}

    def slow(ctx: JobContext) -> None:
        clock.advance(seconds=61)  # le bail expire pendant l'exécution…
        assert other.claim("B", lease=LEASE) is not None  # …un autre worker reprend la tâche
        seen["lost_before"] = ctx.lease_lost()
        Heartbeat(queue, ctx.task.id, "w1", LEASE, timedelta(seconds=20)).beat()

    made = queue.enqueue("slow")
    build_worker(migrated, queue, clock, registry_of(slow=slow), stop).run_once()
    task = queue.get(made.task.id)
    assert task is not None and task.statut == "en_cours" and task.verrou_par == "B"  # B garde la tâche
    assert journal_actions(migrated) == ["jobs.task.recovered"]


def test_heartbeat_renews_until_the_lease_is_lost(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo")
    task = queue.claim("A", lease=LEASE)
    assert task is not None
    beat = Heartbeat(queue, task.id, "A", LEASE, timedelta(seconds=20))
    clock.advance(seconds=50)
    assert beat.beat() is True and beat.lost is False
    clock.advance(seconds=100)
    assert queue.claim("B", lease=LEASE) is not None
    assert beat.beat() is False and beat.lost is True
    assert beat.beat() is False  # une fois perdu, définitivement perdu


def test_run_drains_the_queue_and_ticks_the_scheduler(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event
) -> None:
    ran: list[str] = []
    registry = registry_of(demo=lambda ctx: ran.append(ctx.task.type))
    scheduler = Scheduler(migrated, queue, clock=clock)
    scheduler.sync([ScheduleDefinition("hourly", "demo", "plateforme", Schedule(every=timedelta(hours=1)))])
    queue.enqueue("demo")
    worker = build_worker(migrated, queue, clock, registry, stop, scheduler=scheduler)
    assert worker.run(until_idle=True) == 1  # le planning n'est pas échu
    clock.advance(hours=1)
    assert worker.run(until_idle=True) == 1  # l'échéance dépose une tâche, exécutée dans la foulée
    assert ran == ["demo", "demo"]


def test_worker_ids_are_unique_by_default(migrated: Engine, queue: TaskQueue, clock: FakeClock, stop: threading.Event) -> None:
    a = Worker(control=migrated, queue=queue, registry=HandlerRegistry(), tenants=None, settings=JobsSettings(), clock=clock, stop=stop)
    b = Worker(control=migrated, queue=queue, registry=HandlerRegistry(), tenants=None, settings=JobsSettings(), clock=clock, stop=stop)
    assert a.worker_id != b.worker_id and ":" in a.worker_id


def test_task_interrupted_is_not_a_failure() -> None:
    assert not issubclass(TaskInterrupted, PermanentTaskError)
