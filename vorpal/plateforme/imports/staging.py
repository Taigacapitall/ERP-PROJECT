"""Zone d'attente des imports (brique H3, ADR-052) : créer, lire, annuler, expirer, purger et rapporter un lot.

Rien n'est écrit dans les tables métier : seules ``plateforme_import_lots`` et ``plateforme_import_lignes``
(base de l'entreprise) reçoivent des données. L'exécution de l'import relève de H4.
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.imports.schema import BatchRow, LineRow
from vorpal.plateforme.imports.templates import neutralize
from vorpal.plateforme.imports.validation import MESSAGES, Analysis, Line
from vorpal.plateforme.security.clock import as_utc

LIFETIME = timedelta(hours=24)
RETENTION = timedelta(days=30)  # l'en-tête d'un lot terminé (sans ses lignes) est gardé ce temps-là
MAX_OPEN_BATCHES = 5
VALIDATING, READY, CANCELLED, EXPIRED = "validating", "ready", "cancelled", "expired"
_OPEN = (VALIDATING, READY)
_CHUNK = 2_000
ACTIONS = ("create", "update", "skip", "reject")


@dataclass(frozen=True)
class Batch:
    id: str
    model: str
    mode: str
    state: str  # état EFFECTIF : un lot dont l'échéance est passée est « expired »
    created_at: datetime
    expires_at: datetime
    format: str
    file_fingerprint: str
    details: dict[str, Any]


def _batch(row: BatchRow, now: datetime) -> Batch:
    state = row.etat
    if state in _OPEN and as_utc(row.expire_le) <= as_utc(now):
        state = EXPIRED
    return Batch(
        row.id, row.modele, row.mode, state, as_utc(row.cree_le), as_utc(row.expire_le), row.format,
        row.empreinte_fichier, json.loads(row.details),
    )  # fmt: skip


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def open_batches(engine: Engine, now: datetime) -> int:
    with Session(engine) as db:
        return int(
            db.scalar(
                select(func.count()).select_from(BatchRow).where(BatchRow.etat.in_(_OPEN), BatchRow.expire_le > now)
            )
            or 0
        )


def summarize(analysis: Analysis) -> dict[str, int]:
    actions: Counter[str] = Counter(line.action for line in analysis.lines)
    return {
        "total": len(analysis.lines),
        **{action: actions[action] for action in ACTIONS},
        "with_warnings": sum(any(p["severity"] == "warning" for p in x.problems) for x in analysis.lines),
        "blank_lines": analysis.blank_lines,
    }


def _row(batch_id: str, line: Line) -> dict[str, Any]:
    return {
        "lot_id": batch_id, "numero": line.number, "action": line.action, "cle": line.key, "libelle": line.label,
        "existant_id": line.existing_id, "existant_version": line.existing_version,
        "existant_empreinte": line.existing_fingerprint, "donnees": _json(line.data),
        "differences": _json(line.differences), "problemes": _json(line.problems),
    }  # fmt: skip


def create_batch(
    engine: Engine,
    *,
    model: str,
    mode: str,
    user_id: str,
    now: datetime,
    file_format: str,
    file_fingerprint: str,
    details: Mapping[str, Any],
    analysis: Analysis,
) -> Batch:
    """En-tête « validating » puis lignes et passage à « ready » d'un seul bloc : jamais de lot prêt partiel."""
    batch_id = str(uuid.uuid4())
    with Session(engine) as db:
        db.add(
            BatchRow(
                id=batch_id, modele=model, mode=mode, etat=VALIDATING, cree_par=user_id, cree_le=now,
                expire_le=now + LIFETIME, format=file_format, empreinte_fichier=file_fingerprint,
                details=_json({**details, "counts": summarize(analysis)}),
            )
        )
        db.commit()
    try:
        with engine.begin() as conn:
            for start in range(0, len(analysis.lines), _CHUNK):
                chunk = analysis.lines[start : start + _CHUNK]
                conn.execute(insert(LineRow), [_row(batch_id, line) for line in chunk])
            conn.execute(update(BatchRow).where(BatchRow.id == batch_id).values(etat=READY))
    except Exception:
        with engine.begin() as conn:  # pas d'en-tête orphelin qui occuperait une place
            conn.execute(delete(BatchRow).where(BatchRow.id == batch_id))
        raise
    found = get_batch(engine, batch_id, now)
    assert found is not None
    return found


def get_batch(engine: Engine, batch_id: str, now: datetime) -> Batch | None:
    with Session(engine) as db:
        row = db.get(BatchRow, batch_id)
        return None if row is None else _batch(row, now)


def list_batches(engine: Engine, now: datetime, models: Sequence[str], limit: int = 50) -> list[Batch]:
    with Session(engine) as db:
        rows = db.scalars(
            select(BatchRow)
            .where(BatchRow.modele.in_(list(models)))
            .order_by(BatchRow.cree_le.desc(), BatchRow.id)
            .limit(limit)
        )
        return [_batch(row, now) for row in rows]


def _line(row: LineRow) -> Line:
    return Line(
        number=row.numero, key=row.cle, label=row.libelle, action=row.action,  # type: ignore[arg-type]
        existing_id=row.existant_id, existing_version=row.existant_version,
        existing_fingerprint=row.existant_empreinte, data=json.loads(row.donnees),
        differences=json.loads(row.differences), problems=json.loads(row.problemes),
    )  # fmt: skip


def read_lines(engine: Engine, batch_id: str, *, after: int, limit: int, action: str | None = None) -> list[Line]:
    """Page par numéro de ligne (curseur stable : les lignes d'un lot ne changent pas)."""
    stmt = select(LineRow).where(LineRow.lot_id == batch_id, LineRow.numero > after)
    if action is not None:
        stmt = stmt.where(LineRow.action == action)
    with Session(engine) as db:
        return [_line(row) for row in db.scalars(stmt.order_by(LineRow.numero).limit(limit))]


def iter_lines(engine: Engine, batch_id: str) -> Iterator[Line]:
    after = 0
    while page := read_lines(engine, batch_id, after=after, limit=_CHUNK):
        yield from page
        after = page[-1].number


def cancel_batch(engine: Engine, batch_id: str, now: datetime) -> Batch | None:
    """Annule un lot ouvert et EFFACE ses lignes. Sans effet sur un lot déjà annulé ou expiré."""
    with engine.begin() as conn:
        done = conn.execute(
            update(BatchRow)
            .where(BatchRow.id == batch_id, BatchRow.etat.in_(_OPEN), BatchRow.expire_le > now)
            .values(etat=CANCELLED, annule_le=now)
        )
        if done.rowcount == 1:
            conn.execute(delete(LineRow).where(LineRow.lot_id == batch_id))
    return get_batch(engine, batch_id, now)


def purge(engine: Engine, now: datetime) -> dict[str, int]:
    """Expire les lots échus, efface leurs lignes, puis les en-têtes plus vieux que la conservation. Idempotent."""
    with engine.begin() as conn:
        expired = conn.execute(
            update(BatchRow).where(BatchRow.etat.in_(_OPEN), BatchRow.expire_le <= now).values(etat=EXPIRED)
        ).rowcount
        closed = select(BatchRow.id).where(BatchRow.etat.in_((CANCELLED, EXPIRED)))
        lines = conn.execute(delete(LineRow).where(LineRow.lot_id.in_(closed))).rowcount
        batches = conn.execute(
            delete(BatchRow).where(BatchRow.etat.in_((CANCELLED, EXPIRED)), BatchRow.expire_le < now - RETENTION)
        ).rowcount
    return {"expired": expired, "lines": lines, "batches": batches}


REPORT_HEADER = ("type", "ligne", "action", "code", "champ", "probleme", "message", "avant", "apres")


def report_csv(engine: Engine, batch: Batch) -> bytes:
    """Rapport complet (chaque ligne du fichier y figure). Toute cellule est protégée contre les formules."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")

    def write(*cells: object) -> None:
        writer.writerow([neutralize("" if c is None else str(c)) for c in cells])

    write(*REPORT_HEADER)
    for column in batch.details["unmatched"]:
        write("colonne_non_reconnue", 1, "", "", column["header"] or f"(colonne {column['index'] + 1})",
              "unmatched_column", "Colonne non reconnue : elle ne sera pas importée.", "", "")  # fmt: skip
    for line in iter_lines(engine, batch.id):
        head = (line.number, line.action, line.key or line.existing_id)
        for problem in line.problems:
            kind = "erreur" if problem["severity"] == "error" else "avertissement"
            code = str(problem["code"])
            write(kind, *head, problem["field"], code, MESSAGES[code], "", "")
        for change in line.differences:
            write("difference", *head, change["field"], "", "", change["before"], change["after"])
        if not line.problems and not line.differences:
            write("ligne", *head, "", "", "", "", "")
    return buffer.getvalue().encode("utf-8-sig")
