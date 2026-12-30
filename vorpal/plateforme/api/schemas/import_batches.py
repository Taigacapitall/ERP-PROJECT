"""Contrats stricts de la zone d'attente des imports (brique H3)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, ResponseModel

ImportModel = Literal["customers", "suppliers", "articles"]
ImportModeCode = Literal["add_only", "update"]
ImportStateCode = Literal[
    "validating", "ready", "cancelled", "expired", "running", "succeeded", "partial", "failed"
]
ImportActionCode = Literal["create", "update", "skip", "reject"]


class ImportUnmatchedOut(ResponseModel):
    index: int
    header: str


class ImportMappedColumnOut(ResponseModel):
    field: str
    column: int
    header: str


class ImportCountsOut(ResponseModel):
    total: int
    create: int
    update: int
    skip: int
    reject: int
    with_warnings: int
    blank_lines: int


class ImportBatchOut(ResponseModel):
    id: str
    template: ImportModel
    mode: ImportModeCode
    state: ImportStateCode
    created_at: IsoDateTimeUtc
    expires_at: IsoDateTimeUtc
    format: Literal["xlsx", "xlsm", "csv"]
    file_fingerprint: str
    mapping: list[ImportMappedColumnOut]
    unmatched: list[ImportUnmatchedOut]
    counts: ImportCountsOut
    file_warnings: list[str]


class ImportBatchListOut(ResponseModel):
    batches: list[ImportBatchOut]


class ImportProblemOut(ResponseModel):
    code: str
    field: str | None
    severity: Literal["error", "warning"]
    message: str


class ImportDifferenceOut(ResponseModel):
    field: str
    before: str | None
    after: str | None


class ImportContactOut(ResponseModel):
    name: str | None
    email: str | None
    phone: str | None
    role: str | None


class ImportLineOut(ResponseModel):
    line: int
    action: ImportActionCode
    code: str
    name: str
    existing_id: str | None
    values: dict[str, str]
    contacts: list[ImportContactOut]
    differences: list[ImportDifferenceOut]
    problems: list[ImportProblemOut]


class ImportLinesOut(ResponseModel):
    items: list[ImportLineOut]
    next_after: int | None
