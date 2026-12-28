"""G2 : gestionnaires intégrés (purge d'idempotence, compactage D7 par entreprise, purge des tâches terminées)."""

from __future__ import annotations

import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.g2_helpers import journal_actions, make_queue, new_box, new_strategy
from tests.plateforme.test_runtime import add_light_company, set_company
from vorpal.plateforme.audit.changes import CompactionReport
from vorpal.plateforme.control.models import CleIdempotence, Tache
from vorpal.plateforme.jobs import handlers
from vorpal.plateforme.jobs.compose import StrategyTenantEngines
from vorpal.plateforme.jobs.context import (
    JobContext,
    PermanentTaskError,
    TaskError,
    TaskInterrupted,
)
from vorpal.plateforme.jobs.handlers import (
    CHANGES_COMPACT,
    IDEMPOTENCY_PURGE,
    IMPORTS_PURGE,
    TASKS_PURGE,
    default_registry,
    default_schedules,
)
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.settings import ChangesSettings, JobsSettings

LEASE = timedelta(seconds=60)


@pytest.fixture
def queue(migrated: Engine, clock: FakeClock) -> TaskQueue:
    return make_queue(migrated, clock)


def context(
    control: Engine, queue: TaskQueue, clock: FakeClock, task_type: str, *, entreprise_id: str | None = None,
    tenants: StrategyTenantEngines | None = None, stop: threading.Event | None = None, **settings: Any,
) -> JobContext:
    made = queue.enqueue(task_type, entreprise_id=entreprise_id)
    task = queue.get(made.task.id)
    assert task is not None
    flag = stop or threading.Event()
    return JobContext(
        task=task, control=control, clock=clock, tenants=tenants, settings=JobsSettings(**settings),
        changes=ChangesSettings(), stop=flag.is_set, lease_lost=lambda: False,
    )


def add_keys(control: Engine, entreprise_id: str, clock: FakeClock, expired: int, valid: int, orphan: int = 0) -> None:
    with Session(control) as s:
        for i in range(expired):
            s.add(CleIdempotence(entreprise_id=entreprise_id, cle=f"exp{i}", empreinte_requete="f", expire_le=clock.now - timedelta(minutes=1 + i)))
        for i in range(valid):
            s.add(CleIdempotence(entreprise_id=entreprise_id, cle=f"ok{i}", empreinte_requete="f", expire_le=clock.now + timedelta(hours=1)))
        for i in range(orphan):  # réservation en cours (statut_http NULL) encore valide
            s.add(CleIdempotence(entreprise_id=entreprise_id, cle=f"run{i}", empreinte_requete="f", statut_http=None, expire_le=clock.now + timedelta(hours=24)))
        s.commit()


def key_count(control: Engine) -> int:
    with Session(control) as s:
        return int(s.execute(select(func.count()).select_from(CleIdempotence)).scalar_one())


# -- 8 : purge d'idempotence -----------------------------------------------------------------------------------
def test_idempotency_purge_removes_only_expired_keys_in_batches_and_is_replayable(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    beta = add_light_company(migrated, strategy, box, "beta")  # type: ignore[arg-type]
    add_keys(migrated, acme, clock, expired=5, valid=2, orphan=1)
    add_keys(migrated, beta, clock, expired=2, valid=1)
    ctx = context(migrated, queue, clock, IDEMPOTENCY_PURGE, batch_size=2)
    summary = handlers.purge_idempotency_keys(ctx)
    assert summary == {"supprimees": 7, "lots": 4}  # 7 expirées, lots de 2 : 2+2+2+1
    assert key_count(migrated) == 4  # 3 valides + 1 réservation en cours : intactes, toutes entreprises confondues
    assert handlers.purge_idempotency_keys(ctx) == {"supprimees": 0, "lots": 0}  # idempotent


def test_idempotency_purge_stops_between_batches_when_asked(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path
) -> None:
    acme = add_light_company(migrated, new_strategy(tmp_path), new_box(), "acme")  # type: ignore[arg-type]
    add_keys(migrated, acme, clock, expired=5, valid=0)
    stop = threading.Event()
    stop.set()
    with pytest.raises(TaskInterrupted):
        handlers.purge_idempotency_keys(context(migrated, queue, clock, IDEMPOTENCY_PURGE, stop=stop, batch_size=2))
    assert key_count(migrated) == 5  # rien n'est parti : jamais de lot commencé après l'arrêt


# -- 9 : compactage par entreprise -----------------------------------------------------------------------------
@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, timedelta]]:
    calls: list[tuple[str, timedelta]] = []
    real = handlers.compact_changes

    def recording(engine: Engine, *, retention: timedelta, now: Any = None) -> CompactionReport:
        calls.append((str(engine.url.database), retention))
        return real(engine, retention=retention, now=now)

    monkeypatch.setattr(handlers, "compact_changes", recording)
    return calls


def test_compaction_runs_on_the_company_of_the_task_with_the_configured_retention(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path, spy: list[tuple[str, timedelta]]
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    add_light_company(migrated, strategy, box, "beta")  # type: ignore[arg-type]
    tenants = StrategyTenantEngines(migrated, strategy, box)  # type: ignore[arg-type]
    ctx = context(migrated, queue, clock, CHANGES_COMPACT, entreprise_id=acme, tenants=tenants)
    summary = handlers.compact_company_changes(ctx)
    assert [c[0].endswith("vorpal_acme.db") for c in spy] == [True] and spy[0][1] == timedelta(days=90)
    assert set(summary) == {"superseded", "purged"}
    again = handlers.compact_company_changes(ctx)  # idempotent : même résultat, aucune erreur
    assert again == summary and len(spy) == 2


def test_a_suspended_company_fails_alone_and_the_others_are_compacted(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path, spy: list[tuple[str, timedelta]]
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    beta = add_light_company(migrated, strategy, box, "beta")  # type: ignore[arg-type]
    set_company(migrated, beta, statut="suspendue")
    for entreprise_id in (acme, beta):
        queue.enqueue(CHANGES_COMPACT, entreprise_id=entreprise_id)
    stop = threading.Event()
    worker = Worker(
        control=migrated, queue=queue, registry=default_registry(), tenants=StrategyTenantEngines(migrated, strategy, box),  # type: ignore[arg-type]
        settings=JobsSettings(), clock=clock, stop=stop, worker_id="w",
    )
    assert worker.run(until_idle=True) == 2
    with Session(migrated) as s:
        statuses = {t.entreprise_id: (t.statut, t.erreur) for t in s.execute(select(Tache)).scalars()}
    assert statuses[acme][0] == "terminee"
    assert statuses[beta][0] == "echouee" and "suspendue" in (statuses[beta][1] or "")
    assert len(spy) == 1 and journal_actions(migrated) == ["jobs.task.dead"]


@pytest.mark.parametrize(
    ("change", "message"),
    [({"nom_base": None}, "base"), ({"identifiants_chiffres": None}, "base"), ({"etat_provisionnement": "echec"}, "provisionnement")],
)
def test_an_unusable_company_is_a_permanent_error(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    set_company(migrated, acme, **change)
    ctx = context(migrated, queue, clock, CHANGES_COMPACT, entreprise_id=acme, tenants=StrategyTenantEngines(migrated, strategy, box))  # type: ignore[arg-type]
    with pytest.raises(PermanentTaskError, match=message):
        handlers.compact_company_changes(ctx)


def test_an_unknown_company_is_a_permanent_error(migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    made = queue.enqueue(CHANGES_COMPACT)
    task = queue.get(made.task.id)
    assert task is not None
    tenants = StrategyTenantEngines(migrated, strategy, box)  # type: ignore[arg-type]
    with pytest.raises(PermanentTaskError), tenants.open("inconnue"):
        pass


def test_an_outdated_schema_is_a_clear_retryable_error(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    monkeypatch.setattr(handlers, "_schema_version", lambda engine: 0)
    ctx = context(migrated, queue, clock, CHANGES_COMPACT, entreprise_id=acme, tenants=StrategyTenantEngines(migrated, strategy, box))  # type: ignore[arg-type]
    with pytest.raises(TaskError, match="d7_migrate_tenants") as info:
        handlers.compact_company_changes(ctx)
    assert not isinstance(info.value, PermanentTaskError)  # on réessaiera après la migration


def test_compaction_needs_a_company(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    with pytest.raises(PermanentTaskError):
        handlers.compact_company_changes(context(migrated, queue, clock, CHANGES_COMPACT))


# -- purge des tâches terminées --------------------------------------------------------------------------------
def test_finished_task_purge_applies_the_retention_and_is_replayable(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    old = queue.enqueue("a").task
    task = queue.claim("w", lease=LEASE)
    assert task is not None and task.id == old.id and queue.complete(task.id, "w")
    clock.advance(days=8)
    keep = queue.enqueue("b").task
    ctx = context(migrated, queue, clock, TASKS_PURGE)
    assert handlers.purge_finished_tasks(ctx) == {"supprimees": 1}
    assert queue.get(old.id) is None and queue.get(keep.id) is not None
    assert handlers.purge_finished_tasks(ctx) == {"supprimees": 0}


# -- registre et planifications par défaut ---------------------------------------------------------------------
def test_default_registry_and_schedules_match() -> None:
    registry = default_registry()
    assert set(registry.types()) == {IDEMPOTENCY_PURGE, CHANGES_COMPACT, TASKS_PURGE, IMPORTS_PURGE}
    definitions = default_schedules(JobsSettings())
    assert {d.type_tache for d in definitions} == set(registry.types())
    assert {d.nom: d.portee for d in definitions} == {
        IDEMPOTENCY_PURGE: "plateforme", CHANGES_COMPACT: "par_entreprise", TASKS_PURGE: "plateforme",
        IMPORTS_PURGE: "par_entreprise",
    }
