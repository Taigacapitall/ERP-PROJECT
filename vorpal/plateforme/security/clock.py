"""Horloge injectable (B4) : toutes les durées sont testées avec une horloge fournie."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Datetime conscient en UTC (SQLite relit les dates sans fuseau : on les suppose UTC)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
