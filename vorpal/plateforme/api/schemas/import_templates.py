"""Contrats des modèles d'import et de la correspondance des colonnes (brique H2)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from vorpal.plateforme.api.schemas.base import ResponseModel

TemplateCode = Literal["customers", "suppliers", "articles"]


class ImportLabelsOut(ResponseModel):
    fr: str
    en: str


class ImportFieldOut(ResponseModel):
    key: str
    label: ImportLabelsOut
    required: bool


class ImportTemplateOut(ResponseModel):
    id: TemplateCode
    label: ImportLabelsOut
    fields: list[ImportFieldOut]


class ImportTemplatesOut(ResponseModel):
    templates: list[ImportTemplateOut]


class ImportMappingIn(BaseModel):
    """En-têtes d'une feuille (rendus par ``/imports/inspect``) et choix éventuels de l'utilisateur."""

    model_config = ConfigDict(extra="forbid")

    template: TemplateCode
    headers: list[Annotated[StrictStr, Field(max_length=10_000)]] = Field(max_length=100)
    choices: dict[Annotated[StrictStr, Field(max_length=64)], StrictInt | None] = Field(
        default_factory=dict, max_length=32,
        description="Champ -> position de la colonne (à partir de 0), ou null pour ne rien associer.",
    )


class ImportColumnOut(ResponseModel):
    index: int
    header: str


class ImportMappedFieldOut(ResponseModel):
    field: str
    required: bool
    column: int | None
    header: str | None
    source: Literal["auto", "manual"] | None


class ImportAmbiguityOut(ResponseModel):
    field: str
    columns: list[int]


class ImportMappingOut(ResponseModel):
    template: TemplateCode
    fields: list[ImportMappedFieldOut]
    unmatched: list[ImportColumnOut]
    ambiguous: list[ImportAmbiguityOut]
    missing_required: list[str]
    complete: bool
