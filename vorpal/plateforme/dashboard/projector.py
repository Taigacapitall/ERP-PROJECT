"""Exécution d'un projecteur sur la base d'UNE entreprise (brique F1, ADR-042).

Source durable : le journal des changements D7, écrit par déclencheur dans la transaction métier.
Le bus d'événements n'est qu'un déclencheur (``subscribe_projection_trigger``).

Garanties : réception et effet dans la même transaction ; effet « retirer l'ancienne contribution,
ajouter la nouvelle » (rejeu, désordre, modification, suppression) ; la ligne d'état du projecteur est
verrouillée pendant tout le lot (deux workers : l'un attend l'autre) ; reconstruction en une seule
transaction (les lecteurs voient l'ancien état jusqu'au commit)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine, Row
from sqlalchemy.exc import DBAPIError, OperationalError

from vorpal.plateforme.audit.changes import ChangeHead, ChangeRow
from vorpal.plateforme.dashboard.contract import Contribution, EntityKey, Projector, Snapshot
from vorpal.plateforme.dashboard.schema import (
    Aggregate,
    Inbox,
    Ledger,
    ProjectorState,
    Reject,
)

_log = logging.getLogger("vorpal.plateforme.dashboard")

#: Identifiants de réception conservés derrière le curseur ; au-delà, l'effet reste idempotent par nature.
INBOX_KEEP = 10_000
ZERO = Decimal("0.0000")


class ProjectionError(Exception):
    """Projection impossible pour toute la base (jamais pour une seule entité : voir les rejets)."""


@dataclass(frozen=True)
class ChangeRef:
    event_id: str
    seq: int
    key: EntityKey


@dataclass(frozen=True)
class RunReport:
    processed: int
    rebuilt: bool
    cursor: int


@dataclass(frozen=True)
class ProjectorStatus:
    name: str
    version: int
    cursor: int
    head: int
    lag: int  # entrées du journal, des types suivis, pas encore projetées
    rejects: int
    last_error: str | None
    rebuilt_at: datetime | None


def _nothing() -> None:
    return None


class ProjectionRunner:
    def __init__(
        self,
        engine: Engine,
        projector: Projector,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        batch_size: int = 200,
        check: Callable[[], None] = _nothing,  # arrêt demandé : lève, la transaction est annulée
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size doit être positif.")
        self._engine = engine
        self._projector = projector
        self._name = projector.name
        self._clock = clock
        self._batch = batch_size
        self._check = check

    # -- entrées publiques -------------------------------------------------------------------
    def run(self) -> RunReport:
        """Rattrape le journal, lot par lot (reconstruit d'abord si nécessaire)."""
        processed, rebuilt = 0, False
        try:
            while True:
                self._check()
                with self._transaction() as conn:
                    state = self._lock(conn)
                    head, purges, horizon = self._head(conn)
                    if self._needs_rebuild(state, head, purges, horizon):
                        processed += self._rebuild(conn)
                        rebuilt = True
                        continue
                    rows = conn.execute(
                        select(ChangeRow.seq, ChangeRow.entity_type, ChangeRow.entity_id)
                        .where(
                            ChangeRow.seq > state.curseur,
                            ChangeRow.seq <= head,
                            ChangeRow.entity_type.in_(sorted(self._projector.entity_types)),
                        )
                        .order_by(ChangeRow.seq)
                        .limit(self._batch)
                    ).all()
                    for row in rows:
                        self._check()
                        ref = ChangeRef(f"d7:{row.seq}", row.seq, EntityKey(row.entity_type, row.entity_id))
                        processed += self._receive(conn, ref)
                    full = len(rows) == self._batch
                    cursor = int(rows[-1].seq) if full else head
                    self._save(conn, curseur=cursor, purges=purges, derniere_erreur=None)
                    conn.execute(
                        delete(Inbox).where(Inbox.projecteur == self._name, Inbox.seq <= cursor - INBOX_KEEP)
                    )
                if not full:
                    return RunReport(processed, rebuilt, cursor)
        except Exception as exc:
            self._remember_error(exc)
            raise

    def deliver(self, refs: Sequence[ChangeRef]) -> int:
        """Applique des réceptions dans l'ordre donné, sans bouger le curseur. Renvoie le nombre d'effets."""
        with self._transaction() as conn:
            state = self._lock(conn)
            if state.version != self._projector.version:
                raise ProjectionError("Projection à reconstruire avant toute réception.")
            return sum(self._receive(conn, ref) for ref in refs)

    def rebuild(self) -> int:
        """Reconstruction complète et atomique ; renvoie le nombre d'entités calculées."""
        try:
            with self._transaction() as conn:
                self._lock(conn)
                return self._rebuild(conn)
        except Exception as exc:
            self._remember_error(exc)
            raise

    @contextmanager
    def consistent_position(self) -> Iterator[tuple[Connection, int]]:
        """F4 : (connexion, rejets) où agrégats et sources correspondent à la MÊME tête du journal.

        Instantané unique (REPEATABLE READ) pris après le verrou des projecteurs ; les changements pas
        encore projetés sont appliqués dans cette transaction, qui est TOUJOURS annulée."""
        with self._engine.connect() as conn:
            if self._engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
                # LOCK TABLE ne fige pas l'instantané : il sera pris après l'attente du verrou.
                conn.execute(text("LOCK TABLE plateforme_projecteurs IN EXCLUSIVE MODE"))
            try:
                state = self._lock(conn)
                head, purges, horizon = self._head(conn)
                if self._needs_rebuild(state, head, purges, horizon):
                    raise ProjectionError("Projection à reconstruire avant toute comparaison.")
                pending = conn.execute(
                    select(ChangeRow.seq, ChangeRow.entity_type, ChangeRow.entity_id)
                    .where(
                        ChangeRow.seq > state.curseur,
                        ChangeRow.seq <= head,
                        ChangeRow.entity_type.in_(sorted(self._projector.entity_types)),
                    )
                    .order_by(ChangeRow.seq)
                ).all()
                for row in pending:
                    self._check()
                    ref = ChangeRef(f"d7:{row.seq}", row.seq, EntityKey(row.entity_type, row.entity_id))
                    self._receive(conn, ref)
                rejects = conn.execute(
                    select(func.count()).select_from(Reject).where(Reject.projecteur == self._name)
                ).scalar_one()
                yield conn, int(rejects)
            finally:
                conn.rollback()

    def status(self) -> ProjectorStatus:
        with self._engine.connect() as conn:
            state = conn.execute(
                select(ProjectorState).where(ProjectorState.nom == self._name)
            ).one_or_none()
            head, _, _ = self._head(conn)
            cursor = int(state.curseur) if state is not None else 0
            lag = conn.execute(
                select(func.count())
                .select_from(ChangeRow)
                .where(ChangeRow.seq > cursor, ChangeRow.entity_type.in_(sorted(self._projector.entity_types)))
            ).scalar_one()
            rejects = conn.execute(
                select(func.count()).select_from(Reject).where(Reject.projecteur == self._name)
            ).scalar_one()
        return ProjectorStatus(
            name=self._name,
            version=int(state.version) if state is not None else 0,
            cursor=cursor,
            head=head,
            lag=int(lag),
            rejects=int(rejects),
            last_error=state.derniere_erreur if state is not None else None,
            rebuilt_at=state.reconstruit_le if state is not None else None,
        )

    # -- transaction et état -----------------------------------------------------------------
    @contextmanager
    def _transaction(self) -> Iterator[Connection]:
        with self._engine.connect() as conn:
            if self._engine.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                # Le reste de l'application peut choisir une autre isolation : ici il faut relire
                # après l'attente du verrou.
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"))
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def _insert(self, conn: Connection, model: type) -> Any:
        return (pg_insert if conn.dialect.name == "postgresql" else sqlite_insert)(model)

    def _lock(self, conn: Connection) -> Row[Any]:
        conn.execute(
            self._insert(conn, ProjectorState)
            .values(nom=self._name, version=0, curseur=0, purges=0)
            .on_conflict_do_nothing()
        )
        row = conn.execute(
            select(ProjectorState.__table__).where(ProjectorState.nom == self._name).with_for_update()
        ).one()
        if row.version > self._projector.version:
            raise ProjectionError(
                f"Projection en version {row.version}, code en version {self._projector.version} : "
                "ce processus est en retard, redémarrez-le."
            )
        return row

    def _save(self, conn: Connection, **values: Any) -> None:
        conn.execute(
            update(ProjectorState)
            .where(ProjectorState.nom == self._name)
            .values(maj_le=self._clock(), **values)
        )

    def _head(self, conn: Connection) -> tuple[int, int, int]:
        row = conn.execute(
            select(ChangeHead.seq, ChangeHead.purges, ChangeHead.horizon).where(ChangeHead.id == 1)
        ).one_or_none()
        if row is None:
            raise ProjectionError("Journal des changements non initialisé.")
        return int(row.seq), int(row.purges), int(row.horizon)

    def _needs_rebuild(self, state: Row[Any], head: int, purges: int, horizon: int) -> bool:
        return bool(
            state.version != self._projector.version
            or state.curseur > head  # base restaurée
            or (state.purges != purges and state.curseur < horizon)  # suppression purgée non vue
        )

    def _remember_error(self, exc: Exception) -> None:
        try:
            with self._transaction() as conn:
                conn.execute(
                    update(ProjectorState)
                    .where(ProjectorState.nom == self._name)
                    .values(derniere_erreur=f"{type(exc).__name__}: {exc}"[:500], maj_le=self._clock())
                )
        except Exception:
            _log.warning("Projecteur %s : erreur non enregistrée.", self._name)

    # -- réception et effet --------------------------------------------------------------------
    def _receive(self, conn: Connection, ref: ChangeRef) -> int:
        made = conn.execute(
            self._insert(conn, Inbox)
            .values(projecteur=self._name, evenement_id=ref.event_id, seq=ref.seq)
            .on_conflict_do_nothing()
            .returning(Inbox.seq)  # rowcount n'est pas fiable ici sur PostgreSQL
        )
        if made.first() is None:
            return 0
        before = self._entry(conn, ref.key)[1]
        after = self._recompute(conn, ref.key, ref.seq)
        for linked in sorted((set(before) | set(after)) - {ref.key}):
            self._recompute(conn, linked, ref.seq)
        return 1

    def _recompute(self, conn: Connection, key: EntityKey, seq: int) -> tuple[EntityKey, ...]:
        """Remplace la contribution de ``key``. Entité illisible : contribution retirée et rejet signalé."""
        savepoint = conn.begin_nested()
        try:
            snapshot = self._projector.compute(conn, key)
            self._replace(conn, key, snapshot)
            savepoint.commit()
        except OperationalError:
            raise  # panne de la base : tout le lot sera rejoué
        except Exception as exc:
            if isinstance(exc, DBAPIError) and exc.connection_invalidated:
                raise
            savepoint.rollback()
            self._replace(conn, key, Snapshot())
            self._reject(conn, key, seq, exc)
            return ()
        conn.execute(delete(Reject).where(*self._where(Reject, key)))
        return snapshot.links

    def _reject(self, conn: Connection, key: EntityKey, seq: int, exc: Exception) -> None:
        message = f"{type(exc).__name__}: {exc}"[:500]
        _log.error("Projecteur %s : %s %s mis de côté (%s).", self._name, key.entity_type, key.entity_id, type(exc).__name__)
        stmt = self._insert(conn, Reject).values(
            projecteur=self._name, entity_type=key.entity_type, entity_id=key.entity_id,
            seq=seq, erreur=message, essais=1, le=self._clock(),
        )
        conn.execute(
            stmt.on_conflict_do_update(
                index_elements=["projecteur", "entity_type", "entity_id"],
                set_={"seq": seq, "erreur": message, "essais": Reject.essais + 1, "le": self._clock()},
            )
        )

    def _where(self, model: Any, key: EntityKey) -> tuple[Any, ...]:
        return (
            model.projecteur == self._name,
            model.entity_type == key.entity_type,
            model.entity_id == key.entity_id,
        )

    def _entry(self, conn: Connection, key: EntityKey) -> tuple[tuple[Contribution, ...], tuple[EntityKey, ...]]:
        row = conn.execute(
            select(Ledger.contributions, Ledger.liens).where(*self._where(Ledger, key))
        ).one_or_none()
        if row is None:
            return (), ()
        contributions = tuple(
            Contribution(m, date.fromisoformat(d), c, Decimal(a), n, x)
            for m, d, c, a, n, x in json.loads(row.contributions)
        )
        return contributions, tuple(EntityKey(t, i) for t, i in json.loads(row.liens))

    def _replace(self, conn: Connection, key: EntityKey, snapshot: Snapshot) -> None:
        old, _ = self._entry(conn, key)
        deltas: dict[tuple[str, date, str, str], tuple[Decimal, int]] = {}
        for sign, items in ((-1, old), (1, snapshot.contributions)):
            for c in items:
                slot = (c.measure, c.day, c.currency, c.dimension)
                amount, count = deltas.get(slot, (ZERO, 0))
                deltas[slot] = (amount + sign * c.amount, count + sign * c.count)
        for slot, (amount, count) in sorted(deltas.items()):
            if amount or count:
                self._add(conn, slot, amount, count)
        conn.execute(delete(Ledger).where(*self._where(Ledger, key)))
        if snapshot.contributions or snapshot.links:
            conn.execute(
                self._insert(conn, Ledger).values(
                    projecteur=self._name, entity_type=key.entity_type, entity_id=key.entity_id,
                    contributions=json.dumps(
                        [[c.measure, c.day.isoformat(), c.currency, str(c.amount), c.count, c.dimension]
                         for c in snapshot.contributions]
                    ),
                    liens=json.dumps([[k.entity_type, k.entity_id] for k in snapshot.links]),
                )
            )

    def _add(self, conn: Connection, slot: tuple[str, date, str, str], amount: Decimal, count: int) -> None:
        measure, day, currency, dimension = slot
        where = (
            Aggregate.projecteur == self._name, Aggregate.mesure == measure, Aggregate.jour == day,
            Aggregate.devise == currency, Aggregate.dimension == dimension,
        )
        row = conn.execute(select(Aggregate.montant, Aggregate.nombre).where(*where)).one_or_none()
        if row is None:
            conn.execute(
                self._insert(conn, Aggregate).values(
                    projecteur=self._name, mesure=measure, jour=day, devise=currency,
                    dimension=dimension, montant=amount, nombre=count,
                )
            )
            return
        total, number = row.montant + amount, row.nombre + count
        if total == 0 and number == 0:
            conn.execute(delete(Aggregate).where(*where))
        else:
            conn.execute(update(Aggregate).where(*where).values(montant=total, nombre=number))

    # -- reconstruction ----------------------------------------------------------------------
    def _rebuild(self, conn: Connection) -> int:
        """Dans la transaction verrouillée. La tête est lue AVANT les entités : tout changement
        postérieur sera rejoué par ``run`` (sans double effet)."""
        head, purges, _ = self._head(conn)
        for model in (Aggregate, Ledger, Inbox, Reject):
            conn.execute(delete(model).where(model.projecteur == self._name))
        todo = sorted(
            EntityKey(r.entity_type, r.entity_id)
            for r in conn.execute(
                select(ChangeRow.entity_type, ChangeRow.entity_id)
                .where(ChangeRow.entity_type.in_(sorted(self._projector.entity_types)))
                .distinct()
            )
        )
        seen = set(todo)
        done = 0
        while todo:
            self._check()
            key = todo.pop()
            for linked in self._recompute(conn, key, head):
                if linked not in seen:
                    seen.add(linked)
                    todo.append(linked)
            done += 1
        now = self._clock()
        self._save(
            conn, version=self._projector.version, curseur=head, purges=purges,
            derniere_erreur=None, reconstruit_le=now,
        )
        return done
