"""Aides communes des tests G2 (file de tâches) : horloge, file, journal, entreprises de doublure SQLite."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import FakeClock
from tests.plateforme.tenancy_helpers import SqliteFileStrategy
from vorpal.plateforme.control.models import JournalControle
from vorpal.plateforme.jobs.queue import RetryPolicy, TaskQueue
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key


def make_queue(control: Engine, clock: FakeClock, **kwargs: Any) -> TaskQueue:
    kwargs.setdefault("retry", RetryPolicy(base=timedelta(seconds=30), cap=timedelta(hours=1)))
    return TaskQueue(control, clock=clock, **kwargs)


def journal_actions(control: Engine) -> list[str]:
    with Session(control) as s:
        return [r for r in s.execute(select(JournalControle.action).order_by(JournalControle.id)).scalars()]


def journal_rows(control: Engine, action: str) -> list[JournalControle]:
    with Session(control) as s:
        return list(s.execute(select(JournalControle).where(JournalControle.action == action)).scalars())


def new_box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


def new_strategy(directory: Path) -> SqliteFileStrategy:
    return SqliteFileStrategy(directory)
