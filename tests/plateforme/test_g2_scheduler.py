"""G2 : planificateur (échéances, retard fusionné, pas de rafale, pas de doublon). Horloge injectée, aucun `sleep`."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.g2_helpers import (
    journal_actions,
    journal_rows,
    make_queue,
    new_box,
    new_strategy,
)
from tests.plateforme.test_runtime import add_light_company, set_company
from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Planification, Tache
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition, Scheduler

HOURLY = ScheduleDefinition("purge", "idempotency.purge", "plateforme", Schedule(every=timedelta(hours=1)))
DAILY = ScheduleDefinition("compact", "changes.compact", "par_entreprise", Schedule(daily_at=time(2, 0)))


@pytest.fixture
def queue(migrated: Engine, clock: FakeClock) -> TaskQueue:
    return make_queue(migrated, clock)


def make_scheduler(control: Engine, queue: TaskQueue, clock: FakeClock) -> Scheduler:
    return Scheduler(control, queue, clock=clock)


def tasks(control: Engine) -> list[Tache]:
    with Session(control) as s:
        return list(s.execute(select(Tache).order_by(Tache.cree_le, Tache.id)).scalars())


def plan(control: Engine, nom: str) -> Planification:
    with Session(control) as s:
        row = s.get(Planification, nom)
        assert row is not None
        s.expunge(row)
        return row


def utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# -- récurrences -----------------------------------------------------------------------------------------------
def test_schedule_needs_exactly_one_recurrence() -> None:
    with pytest.raises(ValidationError):
        Schedule()
    with pytest.raises(ValidationError):
        Schedule(every=timedelta(hours=1), daily_at=time(2, 0))
    with pytest.raises(ValidationError):
        Schedule(every=timedelta(0))


def test_next_after_interval_and_daily() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    assert Schedule(every=timedelta(hours=1)).next_after(now) == now + timedelta(hours=1)
    daily = Schedule(daily_at=time(2, 0))
    assert daily.next_after(now) == datetime(2026, 12, 17, 2, 0, tzinfo=UTC)
    assert daily.next_after(datetime(2026, 12, 16, 1, 0, tzinfo=UTC)) == datetime(2026, 12, 16, 2, 0, tzinfo=UTC)
    assert daily.next_after(datetime(2026, 12, 16, 2, 0, tzinfo=UTC)) == datetime(2026, 12, 17, 2, 0, tzinfo=UTC)


# -- définitions -------------------------------------------------------------------------------------------------
def test_sync_creates_definitions_once_and_keeps_the_pending_due_date(
    migrated: Engine, queue: TaskQueue, clock: FakeClock
) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY, DAILY])
    first = plan(migrated, "purge")
    assert utc(first.prochaine_echeance) == clock.now + timedelta(hours=1) and first.derniere_execution is None
    clock.advance(minutes=10)
    sched.sync([HOURLY, DAILY])  # idempotent : l'échéance en attente ne bouge pas
    assert plan(migrated, "purge").prochaine_echeance == first.prochaine_echeance
    sched.sync([ScheduleDefinition("purge", "idempotency.purge", "plateforme", Schedule(every=timedelta(minutes=30)))])
    changed = plan(migrated, "purge")
    assert changed.intervalle_secondes == 1800  # la définition du code fait foi
    assert utc(changed.prochaine_echeance) == clock.now + timedelta(minutes=30)  # recalculée


def test_sync_never_deletes_or_reactivates(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    with Session(migrated) as s:
        s.execute(update(Planification).values(actif=False))
        s.commit()
    sched.sync([])
    sched.sync([HOURLY])
    assert plan(migrated, "purge").actif is False  # l'exploitation a désactivé : le code ne le rétablit pas


# -- échéances ---------------------------------------------------------------------------------------------------
def test_nothing_is_deposited_before_the_due_date(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    clock.advance(minutes=59)
    assert sched.tick() == []
    assert tasks(migrated) == []


def test_a_due_schedule_deposits_one_task_and_moves_to_the_next_due_date(
    migrated: Engine, queue: TaskQueue, clock: FakeClock
) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    clock.advance(hours=1)
    reports = sched.tick()
    assert [(r.nom, r.deposited) for r in reports] == [("purge", 1)]
    (task,) = tasks(migrated)
    assert (task.type, task.entreprise_id, task.statut) == ("idempotency.purge", None, "en_attente")
    row = plan(migrated, "purge")
    assert utc(row.prochaine_echeance) == clock.now + timedelta(hours=1)
    assert row.derniere_execution is not None and utc(row.derniere_execution) == clock.now
    assert journal_actions(migrated) == []  # à l'heure : rien d'anormal à tracer
    assert sched.tick() == []  # même instant : pas de second dépôt


def test_a_long_outage_deposits_one_task_traces_the_gap_and_never_bursts(
    migrated: Engine, queue: TaskQueue, clock: FakeClock
) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    clock.advance(hours=10, minutes=30)  # 10 échéances manquées
    assert [r.deposited for r in sched.tick()] == [1]
    assert len(tasks(migrated)) == 1
    assert utc(plan(migrated, "purge").prochaine_echeance) == clock.now + timedelta(hours=1)  # depuis maintenant
    missed = journal_rows(migrated, "jobs.schedule.missed")
    assert len(missed) == 1 and missed[0].details["nom"] == "purge"
    assert missed[0].details["retard_secondes"] == 9 * 3600 + 1800  # échéance prévue à +1 h, constatée à +10 h 30
    clock.advance(minutes=1)
    assert sched.tick() == []  # pas de rafale au redémarrage


def test_two_schedulers_on_the_same_due_date_deposit_one_task(
    migrated: Engine, queue: TaskQueue, clock: FakeClock
) -> None:
    first, second = make_scheduler(migrated, queue, clock), make_scheduler(migrated, queue, clock)
    first.sync([HOURLY])
    clock.advance(hours=1)
    deposited = [r.deposited for r in first.tick() + second.tick()]
    assert sum(deposited) == 1 and len(tasks(migrated)) == 1


def test_a_task_still_active_absorbs_the_next_due_date_and_leaves_a_trace(
    migrated: Engine, queue: TaskQueue, clock: FakeClock
) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    clock.advance(hours=1)
    sched.tick()
    clock.advance(hours=1)  # la tâche précédente n'a pas été exécutée
    assert [r.deposited for r in sched.tick()] == [0]
    assert len(tasks(migrated)) == 1
    assert len(journal_rows(migrated, "jobs.schedule.merged")) == 1


def test_per_company_schedule_targets_only_active_provisioned_companies(
    migrated: Engine, queue: TaskQueue, clock: FakeClock, tmp_path: Path
) -> None:
    strategy, box = new_strategy(tmp_path), new_box()
    acme = add_light_company(migrated, strategy, box, "acme")  # type: ignore[arg-type]
    beta = add_light_company(migrated, strategy, box, "beta")  # type: ignore[arg-type]
    gone = add_light_company(migrated, strategy, box, "gone")  # type: ignore[arg-type]
    pending = add_light_company(migrated, strategy, box, "pending")  # type: ignore[arg-type]
    set_company(migrated, gone, statut="suspendue")
    set_company(migrated, pending, etat_provisionnement="schema_applique")
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([DAILY])
    clock.advance(days=1)
    (report,) = sched.tick()
    assert report.deposited == 2
    assert sorted(t.entreprise_id or "" for t in tasks(migrated)) == sorted([acme, beta])
    assert {t.type for t in tasks(migrated)} == {"changes.compact"}


def test_inactive_schedule_is_ignored(migrated: Engine, queue: TaskQueue, clock: FakeClock) -> None:
    sched = make_scheduler(migrated, queue, clock)
    sched.sync([HOURLY])
    with Session(migrated) as s:
        s.execute(update(Planification).values(actif=False))
        s.commit()
    clock.advance(hours=3)
    assert sched.tick() == [] and tasks(migrated) == []
