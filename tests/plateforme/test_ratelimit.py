"""Tests B4 : limitation de débit par jeton de seau (SQLite et PostgreSQL)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from vorpal.plateforme.security.ratelimit import BucketSpec, consume

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def test_bucket_exhaustion_refill_and_cap(db: Session) -> None:
    spec = BucketSpec(capacity=3, refill_per_second=1.0)
    assert [consume(db, "k", spec, now=NOW).allowed for _ in range(4)] == [True, True, True, False]
    denied = consume(db, "k", spec, now=NOW)
    assert not denied.allowed and denied.retry_after is not None
    assert 0 < denied.retry_after.total_seconds() <= 1.0
    assert consume(db, "k", spec, now=NOW + timedelta(seconds=2)).allowed
    later = NOW + timedelta(hours=1)  # plafonné à la capacité
    assert [consume(db, "k", spec, now=later).allowed for _ in range(4)] == [True, True, True, False]


def test_buckets_are_independent_and_clock_never_goes_back(db: Session) -> None:
    spec = BucketSpec(capacity=1, refill_per_second=0.0)
    assert consume(db, "a", spec, now=NOW).allowed
    assert not consume(db, "a", spec, now=NOW).allowed
    assert consume(db, "b", spec, now=NOW).allowed
    assert not consume(db, "a", spec, now=NOW - timedelta(days=1)).allowed
    assert consume(db, "a", spec, now=NOW).retry_after is None  # pas de recharge : pas d'attente


def test_concurrent_consumers_never_overspend(migrated: Engine) -> None:
    spec = BucketSpec(capacity=5, refill_per_second=0.0)
    results: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        outcome = "error"
        try:
            with Session(migrated) as session:
                outcome = "ok" if consume(session, "shared", spec, now=NOW).allowed else "denied"
                session.commit()
        except OperationalError:
            outcome = "error"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    allowed, errors = results.count("ok"), results.count("error")
    assert allowed <= 5
    if migrated.dialect.name == "postgresql":
        assert allowed == 5 and errors == 0
    else:  # SQLite : écrivains sérialisés ; un verrou occupé peut refuser, jamais sur-dépenser
        assert allowed == 5 or errors > 0
