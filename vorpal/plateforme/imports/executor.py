"""Moteur d'exécution d'un lot d'import (H4, ADR-053) : répétable, sans doublon ni écrasement.

Aucune écriture directe : ``Writer`` passe par les services métier, ``Journal`` garde la trace par ligne.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol

from vorpal.plateforme.imports.validation import Line, fingerprint

STARTED, DONE, CONFLICT, FAILED = "started", "done", "conflict", "failed"


class LineRejected(Exception):
    """Refus métier d'une ligne : ``code`` stable, jamais de donnée du fichier."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Writer(Protocol):
    def current(self, record_id: str) -> Mapping[str, Any] | None:
        """Même forme que ``ImportReader.records()``."""
        ...

    def matches(self, record: Mapping[str, Any], data: Mapping[str, Any]) -> bool: ...

    def create(self, record_id: str, data: Mapping[str, Any]) -> None: ...

    def update(self, record_id: str, data: Mapping[str, Any], version: int | None) -> None: ...


class Journal(Protocol):
    def get(self, key: str) -> str | None: ...

    def put(self, key: str, state: str, code: str | None = None) -> None: ...


def line_key(batch_id: str, line: Line) -> str:
    return f"{batch_id}:{line.number}:{line.existing_fingerprint or 'new'}"


def record_id(batch_id: str, line: Line) -> str:
    """Identifiant déterministe : une reprise vise le même enregistrement."""
    return line.existing_id or line.key or str(uuid.uuid5(uuid.NAMESPACE_URL, f"{batch_id}:{line.number}"))


def _apply(line: Line, target: str, writer: Writer, interrupted: bool) -> tuple[str, str | None]:
    found = writer.current(target)
    if found is not None and interrupted and writer.matches(found, line.data):
        return DONE, None  # écrit avant l'arrêt, trace non posée
    if line.action == "create":
        if found is not None:
            return CONFLICT, "already_exists"
        writer.create(target, line.data)
    else:
        if found is None or fingerprint(found) != line.existing_fingerprint:
            return CONFLICT, "changed_since_preview"
        writer.update(target, line.data, line.existing_version)
    return DONE, None


def execute(
    batch_id: str,
    lines: Iterable[Line],
    writer: Writer,
    journal: Journal,
    check: Callable[[], None],
) -> dict[str, int]:
    """``check`` (droits, arrêt demandé) est appelé avant chaque écriture ; son exception arrête le lot.

    Une erreur imprévue remonte : la ligne reste « started » et la reprise la contrôle.
    """
    counts = {DONE: 0, CONFLICT: 0, FAILED: 0}
    for line in lines:
        if line.action not in ("create", "update"):
            continue
        key = line_key(batch_id, line)
        before = journal.get(key)
        if before == DONE:
            counts[DONE] += 1
            continue
        check()
        journal.put(key, STARTED)
        try:
            state, code = _apply(line, record_id(batch_id, line), writer, before == STARTED)
        except LineRejected as refused:
            state, code = FAILED, refused.code
        journal.put(key, state, code)
        counts[state] += 1
    return counts


def status(counts: Mapping[str, int]) -> str:
    if counts[CONFLICT] + counts[FAILED] == 0:
        return "succeeded"
    return "partial" if counts[DONE] else "failed"
