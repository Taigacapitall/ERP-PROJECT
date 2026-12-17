"""G2 : file de tâches (dépôt, réservation, bail, échec, relance, tâche morte). SQLite et PostgreSQL, sans `sleep`."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.engine import Engine

from tests.plateforme.conftest import FakeClock
from tests.plateforme.g2_helpers import journal_actions, journal_rows, make_queue
from vorpal.core.errors import ValidationError
from vorpal.plateforme.jobs.queue import FailOutcome, RetryPolicy, TaskQueue

LEASE = timedelta(seconds=60)


@pytest.fixture
def queue(migrated: Engine, clock: FakeClock) -> TaskQueue:
    return make_queue(migrated, clock)


def test_enqueue_stores_a_pending_task_with_defaults(queue: TaskQueue, clock: FakeClock) -> None:
    made = queue.enqueue("demo", payload={"n": 1})
    task = queue.get(made.task.id)
    assert made.created and task is not None
    assert (task.type, task.statut, task.tentatives, task.max_tentatives) == ("demo", "en_attente", 0, 5)
    assert task.entreprise_id is None and task.payload == {"n": 1} and task.verrou_par is None
    assert task.planifiee_le == clock.now  # dates relues avec fuseau, même sur SQLite


@pytest.mark.parametrize("key", ["password", "db_password", "Secret", "api_key", "TOKEN", "private_key"])
def test_payload_refuses_secret_looking_keys(queue: TaskQueue, key: str) -> None:
    with pytest.raises(ValidationError):
        queue.enqueue("demo", payload={"a": {key: "x"}})


def test_payload_must_be_json(queue: TaskQueue) -> None:
    with pytest.raises(ValidationError):
        queue.enqueue("demo", payload={"a": object()})


def test_dedup_key_gives_one_active_task_and_can_be_reused_after_the_end(queue: TaskQueue) -> None:
    first = queue.enqueue("demo", dedup_key="k")
    again = queue.enqueue("demo", dedup_key="k")
    assert first.created and not again.created and again.task.id == first.task.id
    claimed = queue.claim("w1", lease=LEASE)
    assert claimed is not None and not queue.enqueue("demo", dedup_key="k").created  # en cours : toujours actif
    assert queue.complete(claimed.id, "w1")
    assert queue.enqueue("demo", dedup_key="k").created  # terminée : redéposable
    dead = queue.claim("w1", lease=LEASE)
    assert dead is not None
    assert queue.fail(dead.id, "w1", "boom", retryable=False) is FailOutcome.DEAD
    assert queue.enqueue("demo", dedup_key="k").created  # morte : redéposable


def test_claim_respects_the_schedule_and_the_order(queue: TaskQueue, clock: FakeClock) -> None:
    later = queue.enqueue("later", run_at=clock.now + timedelta(minutes=5)).task
    older = queue.enqueue("older", run_at=clock.now - timedelta(minutes=2)).task
    newer = queue.enqueue("newer").task
    first, second = queue.claim("w", lease=LEASE), queue.claim("w", lease=LEASE)
    assert first is not None and second is not None
    assert (first.id, second.id) == (older.id, newer.id)
    assert queue.claim("w", lease=LEASE) is None  # `later` n'est pas échue
    assert queue.complete(first.id, "w") and queue.complete(second.id, "w")  # sinon leur bail expirerait
    clock.advance(minutes=5)
    third = queue.claim("w", lease=LEASE)
    assert third is not None and third.id == later.id


def test_claim_sets_the_lease_and_counts_the_attempt(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo")
    task = queue.claim("w1", lease=LEASE)
    assert task is not None
    assert (task.statut, task.verrou_par, task.tentatives) == ("en_cours", "w1", 1)
    assert task.verrou_jusqu_a == clock.now + LEASE
    assert queue.claim("w2", lease=LEASE) is None  # une tâche en cours n'est pas réservée deux fois


def test_complete_requires_the_lease_holder(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo")
    task = queue.claim("w1", lease=LEASE)
    assert task is not None
    assert queue.complete(task.id, "intrus") is False
    assert queue.complete(task.id, "w1") is True
    done = queue.get(task.id)
    assert done is not None and done.statut == "terminee" and done.termine_le == clock.now
    assert done.verrou_par is None and done.erreur is None
    assert queue.complete(task.id, "w1") is False  # déjà terminée


def test_failure_schedules_a_retry_with_growing_delay_then_the_task_dies(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo", max_attempts=3)
    for attempt, delay in ((1, 30), (2, 60)):
        task = queue.claim("w", lease=LEASE)
        assert task is not None and task.tentatives == attempt
        assert queue.fail(task.id, "w", "boom") is FailOutcome.RETRY
        waiting = queue.get(task.id)
        assert waiting is not None and waiting.statut == "en_attente" and waiting.verrou_par is None
        assert waiting.planifiee_le == clock.now + timedelta(seconds=delay)
        assert queue.claim("w", lease=LEASE) is None  # pas avant le délai
        clock.advance(seconds=delay)
    last = queue.claim("w", lease=LEASE)
    assert last is not None and last.tentatives == 3
    assert queue.fail(last.id, "w", "boom") is FailOutcome.DEAD
    dead = queue.get(last.id)
    assert dead is not None and dead.statut == "echouee" and dead.tentatives >= dead.max_tentatives
    assert dead.termine_le == clock.now and dead.erreur == "boom"
    assert journal_actions(queue._control) == ["jobs.task.failed", "jobs.task.failed", "jobs.task.dead"]


def test_the_retry_delay_is_capped() -> None:
    policy = RetryPolicy(base=timedelta(seconds=30), cap=timedelta(hours=1))
    assert [policy.delay(n).total_seconds() for n in (1, 2, 3, 8, 50)] == [30, 60, 120, 3600, 3600]


def test_a_permanent_failure_kills_the_task_at_once(queue: TaskQueue) -> None:
    queue.enqueue("demo")
    task = queue.claim("w", lease=LEASE)
    assert task is not None
    assert queue.fail(task.id, "w", "inutile de réessayer", retryable=False) is FailOutcome.DEAD
    assert queue.claim("w", lease=LEASE) is None


def test_a_worker_that_lost_its_lease_cannot_fail_renew_or_complete(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo")
    a = queue.claim("A", lease=LEASE)
    assert a is not None
    clock.advance(seconds=61)  # le bail de A est expiré : la tâche est reprise par B
    b = queue.claim("B", lease=LEASE)
    assert b is not None and b.id == a.id and (b.verrou_par, b.tentatives) == ("B", 2)
    assert queue.renew(a.id, "A", lease=LEASE) is False
    assert queue.fail(a.id, "A", "tard") is FailOutcome.LOST
    assert queue.complete(a.id, "A") is False
    assert queue.release(a.id, "A") is False
    current = queue.get(a.id)
    assert current is not None and current.statut == "en_cours" and current.verrou_par == "B"
    assert journal_actions(queue._control) == ["jobs.task.recovered"]
    assert queue.complete(a.id, "B") is True


def test_renew_pushes_the_lease_forward(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("demo")
    task = queue.claim("A", lease=LEASE)
    assert task is not None
    clock.advance(seconds=50)
    assert queue.renew(task.id, "A", lease=LEASE) is True
    clock.advance(seconds=50)  # 100 s après la réservation : sans renouvellement, le bail serait expiré
    assert queue.claim("B", lease=LEASE) is None
    clock.advance(seconds=11)
    assert queue.claim("B", lease=LEASE) is not None


def test_a_task_that_keeps_crashing_workers_dies_instead_of_looping(queue: TaskQueue, clock: FakeClock) -> None:
    made = queue.enqueue("demo", max_attempts=2)
    for worker in ("A", "B"):  # deux réservations, deux plantages (bail jamais renouvelé ni rendu)
        assert queue.claim(worker, lease=LEASE) is not None
        clock.advance(seconds=61)
    assert queue.claim("C", lease=LEASE) is None
    dead = queue.get(made.task.id)
    assert dead is not None and dead.statut == "echouee" and dead.verrou_par is None
    assert dead.erreur is not None and "bail expiré" in dead.erreur
    assert journal_actions(queue._control)[-1] == "jobs.task.dead"


def test_release_gives_the_task_back_without_burning_an_attempt(queue: TaskQueue) -> None:
    made = queue.enqueue("demo")
    task = queue.claim("A", lease=LEASE)
    assert task is not None and queue.release(task.id, "A") is True
    back = queue.get(made.task.id)
    assert back is not None and (back.statut, back.tentatives, back.verrou_par) == ("en_attente", 0, None)
    again = queue.claim("B", lease=LEASE)
    assert again is not None and again.tentatives == 1


def test_manual_retry_only_for_dead_tasks(queue: TaskQueue, clock: FakeClock) -> None:
    made = queue.enqueue("demo")
    assert queue.retry(made.task.id) is False  # en attente : rien à relancer
    task = queue.claim("w", lease=LEASE)
    assert task is not None
    queue.fail(task.id, "w", "boom", retryable=False)
    assert queue.retry(made.task.id) is True
    again = queue.get(made.task.id)
    assert again is not None and (again.statut, again.tentatives, again.erreur) == ("en_attente", 0, None)
    assert again.termine_le is None and again.planifiee_le == clock.now
    assert len(journal_rows(queue._control, "jobs.task.retried")) == 1
    assert queue.retry("inconnue") is False


def test_manual_retry_is_refused_when_an_active_task_has_the_same_key(queue: TaskQueue) -> None:
    first = queue.enqueue("demo", dedup_key="k")
    task = queue.claim("w", lease=LEASE)
    assert task is not None
    queue.fail(task.id, "w", "boom", retryable=False)
    assert queue.enqueue("demo", dedup_key="k").created  # une nouvelle tâche active a pris la clé
    with pytest.raises(ValidationError):
        queue.retry(first.task.id)


def test_errors_are_scrubbed_and_truncated(queue: TaskQueue) -> None:
    queue.enqueue("demo")
    task = queue.claim("w", lease=LEASE)
    assert task is not None
    queue.fail(task.id, "w", "connexion postgresql://vorpal:hunter2@db/x password=hunter3 " + "z" * 900)
    stored = queue.get(task.id)
    assert stored is not None and stored.erreur is not None
    assert "hunter2" not in stored.erreur and "hunter3" not in stored.erreur and len(stored.erreur) <= 300
    details = str([r.details for r in journal_rows(queue._control, "jobs.task.failed")])
    assert "hunter" not in details


def test_purge_finished_keeps_recent_and_active_tasks(queue: TaskQueue, clock: FakeClock) -> None:
    done_old = queue.enqueue("a").task
    dead_old = queue.enqueue("b").task
    for _ in range(2):
        task = queue.claim("w", lease=LEASE)
        assert task is not None
        if task.id == done_old.id:
            queue.complete(task.id, "w")
        else:
            queue.fail(task.id, "w", "x", retryable=False)
    clock.advance(days=8)
    done_recent = queue.enqueue("c").task
    claimed = queue.claim("w", lease=LEASE)
    assert claimed is not None and claimed.id == done_recent.id and queue.complete(claimed.id, "w")
    pending = queue.enqueue("d").task
    removed = queue.purge_finished(
        done_before=clock.now - timedelta(days=7), failed_before=clock.now - timedelta(days=30), limit=100
    )
    assert removed == 1  # `a` seule : `b` (morte) attend 30 jours, `c` est récente, `d` est en attente
    assert queue.get(done_old.id) is None
    assert all(queue.get(t.id) is not None for t in (dead_old, done_recent, pending))
    clock.advance(days=30)
    assert queue.purge_finished(
        done_before=clock.now - timedelta(days=7), failed_before=clock.now - timedelta(days=30), limit=1
    ) == 1  # le plafond de lot est respecté
    assert queue.get(pending.id) is not None  # jamais une tâche active


def test_stats(queue: TaskQueue, clock: FakeClock) -> None:
    queue.enqueue("a")
    queue.enqueue("b")
    task = queue.claim("w", lease=LEASE)
    assert task is not None
    queue.fail(task.id, "w", "x", retryable=False)
    clock.advance(seconds=90)
    stats = queue.stats()
    assert stats.by_status == {"en_attente": 1, "echouee": 1} and stats.dead == 1
    assert stats.oldest_pending_seconds == 90
