"""Réponse D7 « flux de changements » (``GET /changes``) : décrit ``changes.py::list_changes``."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, Page, ResponseModel

#: Types d'entité suivis (``data/change_entities.json``) ; comparés à ce fichier par un test.
ChangeEntityType = Literal["customer", "payment", "invoice", "quote", "order", "supplier_invoice"]
#: Opérations du journal (``audit.changes.OP_UPSERT`` et ``OP_DELETE``) ; comparées par un test.
ChangeOp = Literal["upsert", "delete"]


class ChangeEntryOut(ResponseModel):
    seq: int
    entity_type: ChangeEntityType
    id: str
    op: ChangeOp
    version: int
    updated_at: IsoDateTimeUtc
    deleted_at: IsoDateTimeUtc | None
    href: str


class ChangePage(Page[ChangeEntryOut]):
    pass
