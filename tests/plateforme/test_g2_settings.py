"""G2 : réglages de la file (`JobsSettings`), valeurs sûres par défaut et refus explicite des valeurs invalides."""

from __future__ import annotations

from datetime import time, timedelta

import pytest

from vorpal.core.errors import ValidationError
from vorpal.plateforme.settings import JobsSettings


def test_defaults_are_the_documented_ones() -> None:
    s = JobsSettings.from_environ({})
    assert s.lease == timedelta(seconds=60) and s.heartbeat == timedelta(seconds=20)
    assert s.poll == timedelta(seconds=5) and s.max_attempts == 5
    assert s.retry_base == timedelta(seconds=30) and s.retry_cap == timedelta(hours=1)
    assert s.done_retention == timedelta(days=7) and s.failed_retention == timedelta(days=30)
    assert s.idempotency_purge_every == timedelta(hours=1)
    assert (s.compact_at, s.task_purge_at) == (time(2, 0), time(3, 30))
    assert s.batch_size == 500


def test_environment_overrides() -> None:
    s = JobsSettings.from_environ(
        {
            "VORPAL_JOBS_LEASE_SECONDS": "90", "VORPAL_JOBS_HEARTBEAT_SECONDS": "30",
            "VORPAL_JOBS_COMPACT_AT": "04:15", "VORPAL_JOBS_MAX_ATTEMPTS": "3",
        }
    )
    assert (s.lease, s.heartbeat, s.compact_at, s.max_attempts) == (
        timedelta(seconds=90), timedelta(seconds=30), time(4, 15), 3,
    )


@pytest.mark.parametrize(
    "env",
    [
        {"VORPAL_JOBS_LEASE_SECONDS": "abc"},
        {"VORPAL_JOBS_LEASE_SECONDS": "0"},
        {"VORPAL_JOBS_MAX_ATTEMPTS": "0"},
        {"VORPAL_JOBS_COMPACT_AT": "25:00"},
        {"VORPAL_JOBS_COMPACT_AT": "2h"},
        {"VORPAL_JOBS_LEASE_SECONDS": "30", "VORPAL_JOBS_HEARTBEAT_SECONDS": "20"},  # bail < 3 battements
        {"VORPAL_JOBS_RETRY_BASE_SECONDS": "100", "VORPAL_JOBS_RETRY_CAP_SECONDS": "50"},
    ],
)
def test_invalid_values_are_refused(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        JobsSettings.from_environ(env)
