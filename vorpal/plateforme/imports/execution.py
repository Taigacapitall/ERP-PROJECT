"""Exécution d'un lot confirmé (H4, ADR-053) : journal en base, états, verrou par lot, résultats.

Tout vit dans la base de L'ENTREPRISE. Aucune donnée du fichier n'est journalisée.
"""

from __future__ import annotations

import csv
import io
import threading
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.imports import staging
from vorpal.plateforme.imports.executor import CONFLICT, DONE, FAILED, STARTED
from vorpal.plateforme.imports.schema import BatchRow, ExecutionRow, JournalRow
from vorpal.plateforme.imports.templates import neutralize
from vorpal.plateforme.imports.validation import Line
from vorpal.plateforme.security.clock import Clock, as_utc

RUNNING, SUCCEEDED, PARTIAL, FAILED_BATCH = "running", "succeeded", "partial", "failed"
FINAL = (SUCCEEDED, PARTIAL, FAILED_BATCH)
EXECUTABLE = ("create", "update")

RESULT_MESSAGES: dict[str, str] = {
    "done": "Ligne importée.",
    "conflict": "Non importée : l'enregistrement a changé depuis l'aperçu.",
    "failed": "Non importée : refusée.",
    "pending": "En attente d'exécution.",
    "not_executed": "Non exécutée : l'import a été arrêté.",
    "skipped": "Ignorée à l'aperçu.",
    "rejected": "Rejetée à l'aperçu.",
}
CODE_MESSAGES: dict[str, str] = {
    "already_exists": "Un enregistrement de ce code existe déjà.",
    "changed_since_preview": "L'enregistrement a changé depuis l'aperçu.",
    "invalid_value": "Une valeur est refusée par le service.",
    "refused_by_rule": "Refusé par une règle métier.",
    "rejected_by_database": "Refusé par la base de données.",
    "permission_revoked": "Les droits nécessaires ont été retirés.",
    "company_unavailable": "L'entreprise n'accepte plus d'écriture.",
    "module_unavailable": "Le module n'est plus disponible.",
    "execution_error": "Erreur technique : relancez l'import.",
}


class StopExecution(Exception):
    """Arrêt définitif demandé par le contrôle avant écriture ; ``code`` stable."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Execution:
    requested_by: str
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    stop_code: str | None


def get_execution(engine: Engine, batch_id: str) -> Execution | None:
    with Session(engine) as db:
        row = db.get(ExecutionRow, batch_id)
        if row is None:
            return None
        return Execution(
            row.demande_par,
            as_utc(row.demande_le),
            None if row.debut_le is None else as_utc(row.debut_le),
            None if row.fin_le is None else as_utc(row.fin_le),
            row.code_arret,
        )


def confirm(engine: Engine, batch_id: str, user_id: str, now: datetime) -> bool:
    """Passe un lot prêt (ou à reprendre) « en cours ». ``False`` : transition refusée.

    La mise à jour est conditionnelle : face à une annulation ou à une purge, une seule gagne.
    """
    with engine.begin() as conn:
        done = conn.execute(
            update(BatchRow)
            .where(
                BatchRow.id == batch_id,
                ((BatchRow.etat == staging.READY) & (BatchRow.expire_le > now))
                | BatchRow.etat.in_((PARTIAL, FAILED_BATCH)),
            )
            .values(etat=RUNNING)
        )
        if done.rowcount != 1:
            return False
        values = {"demande_par": user_id, "demande_le": now, "fin_le": None, "code_arret": None}
        again = conn.execute(update(ExecutionRow).where(ExecutionRow.lot_id == batch_id).values(**values))
        if again.rowcount == 0:
            conn.execute(insert(ExecutionRow).values(lot_id=batch_id, **values))
    return True


def mark_started(engine: Engine, batch_id: str, now: datetime) -> None:
    with engine.begin() as conn:
        conn.execute(
            update(ExecutionRow)
            .where(ExecutionRow.lot_id == batch_id, ExecutionRow.debut_le.is_(None))
            .values(debut_le=now)
        )


def journal_counts(engine: Engine, batch_id: str) -> dict[str, int]:
    with Session(engine) as db:
        rows = db.execute(
            select(JournalRow.etat, func.count()).where(JournalRow.lot_id == batch_id).group_by(JournalRow.etat)
        )
        found = {str(state): int(n) for state, n in rows}
    return {state: found.get(state, 0) for state in (STARTED, DONE, CONFLICT, FAILED)}


def finish(engine: Engine, batch_id: str, state: str, now: datetime, code: str | None = None) -> bool:
    """État final, une seule fois (``False`` si le lot n'était plus « en cours »)."""
    with engine.begin() as conn:
        done = conn.execute(
            update(BatchRow).where(BatchRow.id == batch_id, BatchRow.etat == RUNNING).values(etat=state)
        )
        if done.rowcount != 1:
            return False
        conn.execute(
            update(ExecutionRow).where(ExecutionRow.lot_id == batch_id).values(fin_le=now, code_arret=code)
        )
    return True


class SqlJournal:
    """Port ``executor.Journal``. Les états sont lus une fois : un seul exécutant écrit (verrou du lot)."""

    def __init__(self, engine: Engine, batch_id: str, clock: Clock) -> None:
        self._engine, self._batch_id, self._clock = engine, batch_id, clock
        with Session(engine) as db:
            rows = db.execute(select(JournalRow.cle, JournalRow.etat).where(JournalRow.lot_id == batch_id))
            self._states: dict[str, str] = {str(k): str(s) for k, s in rows}

    def get(self, key: str) -> str | None:
        return self._states.get(key)

    def put(self, key: str, state: str, code: str | None = None) -> None:
        values = {"etat": state, "code": code, "maj_le": self._clock()}
        with self._engine.begin() as conn:
            if key in self._states:
                conn.execute(update(JournalRow).where(JournalRow.cle == key).values(**values))
            else:
                number = int(key.split(":")[1])
                conn.execute(
                    insert(JournalRow).values(cle=key, lot_id=self._batch_id, numero=number, **values)
                )
        self._states[key] = state


_local_locks: dict[str, threading.Lock] = {}
_local_guard = threading.Lock()


@contextmanager
def batch_lock(engine: Engine, batch_id: str) -> Iterator[object]:
    """Un seul exécutant par lot. Rend ``None`` si le verrou est pris, sinon une sonde à rappeler avant d'écrire.

    PostgreSQL : verrou consultatif de SESSION, libéré par le serveur si le processus meurt. La sonde échoue si
    la connexion qui le porte est perdue. SQLite (tests) : verrou local au processus.
    """
    if engine.dialect.name != "postgresql":
        with _local_guard:
            local = _local_locks.setdefault(f"{engine.url}:{batch_id}", threading.Lock())
        if not local.acquire(blocking=False):
            yield None
            return
        try:
            yield lambda: None
        finally:
            local.release()
        return
    key = {"k": f"vorpal.import:{batch_id}"}
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        if not conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), key):
            yield None
            return
        try:
            yield lambda: conn.execute(text("SELECT 1"))
        finally:
            try:
                conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)
            except Exception:
                conn.invalidate()  # connexion perdue : le serveur a déjà libéré le verrou


@dataclass(frozen=True)
class LineResult:
    line: int
    action: str
    code: str
    result: str
    reason: str | None

    @property
    def message(self) -> str:
        base = RESULT_MESSAGES[self.result]
        detail = CODE_MESSAGES.get(self.reason or "")
        return f"{base} {detail}" if detail else base


def _result(line: Line, entry: tuple[str, str | None] | None, state: str) -> LineResult:
    reason = None
    if line.action == "skip":
        result = "skipped"
    elif line.action == "reject":
        result = "rejected"
    elif entry is None or entry[0] == STARTED:
        result = "not_executed" if state in FINAL else "pending"
    else:
        result, reason = entry
    return LineResult(line.number, line.action, line.key or line.existing_id or "", result, reason)


def results(engine: Engine, batch: staging.Batch, lines: Sequence[Line]) -> list[LineResult]:
    if not lines:
        return []
    with Session(engine) as db:
        rows = db.execute(
            select(JournalRow.numero, JournalRow.etat, JournalRow.code).where(
                JournalRow.lot_id == batch.id,
                JournalRow.numero.between(lines[0].number, lines[-1].number),
            )
        )
        found = {int(n): (str(s), c) for n, s, c in rows}
    return [_result(line, found.get(line.number), batch.state) for line in lines]


REPORT_HEADER = ("ligne", "action", "code", "resultat", "motif", "message")


def results_csv(engine: Engine, batch: staging.Batch) -> bytes:
    """Une ligne par ligne du fichier. Toute cellule est protégée contre les formules."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(REPORT_HEADER)
    after = 0
    while page := staging.read_lines(engine, batch.id, after=after, limit=2_000):
        for item in results(engine, batch, page):
            cells = (item.line, item.action, item.code, item.result, item.reason or "", item.message)
            writer.writerow([neutralize(str(c)) for c in cells])
        after = page[-1].number
    return buffer.getvalue().encode("utf-8-sig")


def final_state(counts: Counter[str] | dict[str, int], stopped: bool) -> str:
    """Après un arrêt : partiel si quelque chose a été écrit, sinon échoué."""
    if not stopped and counts.get(CONFLICT, 0) + counts.get(FAILED, 0) == 0:
        return SUCCEEDED
    return PARTIAL if counts.get(DONE, 0) else FAILED_BATCH
