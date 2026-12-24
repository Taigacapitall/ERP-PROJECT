"""Réponses de la séparation des tâches (brique B7), typées comme le reste de l'API (D8)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, MoneyOut, ResponseModel

#: Comparé à ``security.approvals.OPERATIONS`` par un test.
ApprovalOperation = Literal[
    "achats.approve",
    "ventes.invoice.issue",
    "ventes.invoice.cancel",
    "ventes.invoice.credit",
    "ventes.payment.cancel",
]
ApprovalStatus = Literal["en_attente", "approuvee", "rejetee", "annulee", "consommee", "expiree"]


class PolicyOut(ResponseModel):
    operation: ApprovalOperation
    createur_distinct: bool
    seuil: MoneyOut | None


class PolicyList(ResponseModel):
    items: list[PolicyOut]


class ApprovalOut(ResponseModel):
    id: str
    operation: ApprovalOperation
    target_id: str
    target_version: int
    status: ApprovalStatus
    requester_id: str
    approver_id: str | None
    montant: MoneyOut | None
    created_at: IsoDateTimeUtc
    expires_at: IsoDateTimeUtc
    decided_at: IsoDateTimeUtc | None
    consumed_at: IsoDateTimeUtc | None


class ApprovalList(ResponseModel):
    items: list[ApprovalOut]
