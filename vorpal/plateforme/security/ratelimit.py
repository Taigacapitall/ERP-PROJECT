"""Limitation de débit par jeton de seau, stockée en base (B4, pas de Redis).

Atomicité sans verrou ni dialecte particulier : chaque mise à jour est conditionnée par la colonne
``version`` lue juste avant (compare-and-swap) ; en cas de concurrence la mise à jour touche 0
ligne et l'opération est rejouée. PostgreSQL (READ COMMITTED) relit la ligne validée par l'autre
transaction ; SQLite sérialise les écrivains. Un seau n'est jamais dépensé deux fois. À la fin des
tentatives, l'opération est refusée (échec fermé). L'appelant valide (``commit``) rapidement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from vorpal.plateforme.control.models import SeauDebit
from vorpal.plateforme.security.clock import as_utc


@dataclass(frozen=True)
class BucketSpec:
    capacity: float
    refill_per_second: float


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    remaining: float
    retry_after: timedelta | None = None


def _ensure_row(db: Session, key: str, spec: BucketSpec, now: datetime) -> None:
    values: dict[str, Any] = {"cle": key, "jetons": spec.capacity, "maj_le": now, "version": 0}
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(pg_insert(SeauDebit).values(**values).on_conflict_do_nothing(index_elements=["cle"]))
    elif dialect == "sqlite":
        db.execute(sqlite_insert(SeauDebit).values(**values).on_conflict_do_nothing(index_elements=["cle"]))
    else:  # pragma: no cover
        raise RuntimeError(f"Dialecte non pris en charge : {dialect}")


def consume(
    db: Session,
    key: str,
    spec: BucketSpec,
    *,
    now: datetime,
    cost: float = 1.0,
    max_retries: int = 25,
) -> RateDecision:
    _ensure_row(db, key, spec, now)
    for _ in range(max_retries):
        row = db.execute(
            select(SeauDebit.jetons, SeauDebit.maj_le, SeauDebit.version).where(SeauDebit.cle == key)
        ).one()
        last = as_utc(row.maj_le)
        elapsed = max(0.0, (now - last).total_seconds())
        tokens = min(spec.capacity, row.jetons + elapsed * spec.refill_per_second)
        allowed = tokens >= cost
        remaining = tokens - cost if allowed else tokens
        result = cast(
            "CursorResult[Any]",
            db.execute(
                update(SeauDebit)
                .where(SeauDebit.cle == key, SeauDebit.version == row.version)
                .values(jetons=remaining, maj_le=max(now, last), version=row.version + 1)
            ),
        )
        if result.rowcount == 1:
            retry = None
            if not allowed and spec.refill_per_second > 0:
                retry = timedelta(seconds=(cost - tokens) / spec.refill_per_second)
            return RateDecision(allowed=allowed, remaining=remaining, retry_after=retry)
    return RateDecision(allowed=False, remaining=0.0, retry_after=timedelta(seconds=1))
