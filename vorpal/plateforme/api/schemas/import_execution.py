"""Contrats stricts de l'exécution d'un import (brique H4)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, ResponseModel
from vorpal.plateforme.api.schemas.import_batches import ImportActionCode, ImportStateCode

ImportResultCode = Literal[
    "done", "conflict", "failed", "pending", "not_executed", "skipped", "rejected"
]


class ImportProgressOut(ResponseModel):
    id: str
    state: ImportStateCode
    total: int
    processed: int
    done: int
    conflict: int
    failed: int
    requested_at: IsoDateTimeUtc | None
    started_at: IsoDateTimeUtc | None
    finished_at: IsoDateTimeUtc | None
    stop_code: str | None
    stop_message: str | None


class ImportLineResultOut(ResponseModel):
    line: int
    action: ImportActionCode
    code: str
    result: ImportResultCode
    reason: str | None
    message: str


class ImportResultsOut(ResponseModel):
    items: list[ImportLineResultOut]
    next_after: int | None
