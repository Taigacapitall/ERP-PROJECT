"""Réponses de la Trésorerie (documentaires, comme les autres familles)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import CurrencyCode, DecimalStr, IsoDate, ResponseModel


class TreasuryAccountOut(ResponseModel):
    id: str
    name: str
    kind: Literal["cash", "bank", "mpesa", "airtel", "orange"]
    currency: CurrencyCode
    active: bool
    balance: DecimalStr | None
    pending: DecimalStr | None


class TreasuryAccountList(ResponseModel):
    items: list[TreasuryAccountOut]


class TreasuryThresholdsOut(ResponseModel):
    approval_usd: DecimalStr | None
    approval_cdf: DecimalStr | None
    receipt_usd: DecimalStr | None
    receipt_cdf: DecimalStr | None


class TreasuryMovementOut(ResponseModel):
    id: str
    group_id: str
    account_id: str
    account_name: str
    direction: Literal["IN", "OUT"]
    amount: DecimalStr
    currency: CurrencyCode
    movement_date: IsoDate
    reason: str
    category: str
    counterparty: str
    created_by: str
    status: Literal["PENDING", "VALIDATED", "REJECTED"]
    approved_by: str | None
    decision_note: str | None
    source_type: str
    source_id: str | None
    reverses_id: str | None
    reversed: bool
    has_attachment: bool
    settled_amount: DecimalStr | None
    settled_currency: CurrencyCode | None


class TreasuryMovementList(ResponseModel):
    items: list[TreasuryMovementOut]


class TreasuryGroupOut(ResponseModel):
    label: str
    currency: CurrencyCode
    amount: DecimalStr


class TreasuryTotalOut(ResponseModel):
    currency: CurrencyCode
    received: DecimalStr
    spent: DecimalStr


class TreasuryMovementReport(ResponseModel):
    items: list[TreasuryMovementOut]
    totals: list[TreasuryTotalOut]
    by_category: list[TreasuryGroupOut]
    by_person: list[TreasuryGroupOut]


class TreasuryUnassignedOut(ResponseModel):
    payment_id: str
    customer_name: str
    amount: DecimalStr
    currency: CurrencyCode
    method: str
    payment_date: IsoDate
    reference: str | None


class TreasuryUnassignedList(ResponseModel):
    items: list[TreasuryUnassignedOut]


class TreasuryPayableOut(ResponseModel):
    invoice_id: str
    reference: str
    supplier_name: str
    currency: CurrencyCode
    due_date: IsoDate
    total_ttc: DecimalStr
    paid: DecimalStr
    pending: DecimalStr
    remaining: DecimalStr


class TreasuryPayableList(ResponseModel):
    items: list[TreasuryPayableOut]


class TreasuryClosingOut(ResponseModel):
    id: str
    account_id: str
    account_name: str
    closing_date: IsoDate
    currency: CurrencyCode
    expected: DecimalStr
    counted: DecimalStr
    difference: DecimalStr
    counted_by: str
    explanation: str | None
    explained_by: str | None
    status: Literal["TO_EXPLAIN", "CLOSED"]


class TreasuryClosingList(ResponseModel):
    items: list[TreasuryClosingOut]
