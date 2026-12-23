"""Contrat de réponse de l'analyse d'un fichier à importer (brique H1)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import ResponseModel


class ImportSheetOut(ResponseModel):
    name: str
    headers: list[str]
    preview_rows: list[list[str]]
    row_count: int


class ImportWarningOut(ResponseModel):
    code: Literal["macros_ignored", "formulas_without_value", "formula_errors", "precision_risk"]
    message: str


class ImportInspectionOut(ResponseModel):
    format: Literal["xlsx", "xlsm", "csv"]
    sheets: list[ImportSheetOut]
    warnings: list[ImportWarningOut]
