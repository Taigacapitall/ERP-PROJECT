"""Contrats de réponse de la Comptabilité (brique I3, stricts : D8)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    DecimalStr,
    IsoDate,
    Page,
    ResponseModel,
    VersionStamp,
)


class AccountOut(ResponseModel):
    id: str
    code: str
    name: str
    reconcilable: bool
    is_active: bool


class AccountItem(AccountOut, VersionStamp):
    pass


class AccountPage(Page[AccountItem]):
    pass


class JournalOut(ResponseModel):
    code: str
    name: str
    kind: str
    currency: str | None
    is_active: bool
    default_account: str | None


class JournalList(ResponseModel):
    items: list[JournalOut]


class FiscalYearOut(ResponseModel):
    code: str
    start: IsoDate
    end: IsoDate
    status: Literal["OPEN", "CLOSED"]


class PeriodsOut(ResponseModel):
    company_currency: CurrencyCode
    locked_until: IsoDate | None
    fiscal_years: list[FiscalYearOut]


class CloseOut(ResponseModel):
    code: str
    closing_entry_id: str | None


class EntryLineOut(ResponseModel):
    account_code: str
    debit: DecimalStr
    credit: DecimalStr
    tx_debit: DecimalStr
    tx_credit: DecimalStr
    label: str
    partner_ref: str | None


class EntryOut(ResponseModel):
    id: str
    number: str
    journal_code: str
    entry_date: IsoDate
    fiscal_year: str
    currency: str
    company_currency: str
    exchange_rate: DecimalStr
    kind: Literal["NORMAL", "CLOSING"]
    label: str
    reference: str
    reversal_of: str | None
    reversed_by: str | None
    total_debit: DecimalStr
    total_credit: DecimalStr
    lines: list[EntryLineOut]


class EntryItem(EntryOut, VersionStamp):
    pass


class EntryPage(Page[EntryItem]):
    pass


class BalanceAmounts(ResponseModel):
    opening_debit: DecimalStr
    opening_credit: DecimalStr
    period_debit: DecimalStr
    period_credit: DecimalStr
    closing_debit: DecimalStr
    closing_credit: DecimalStr


class BalanceRow(BalanceAmounts):
    code: str
    name: str


class TrialBalanceOut(ResponseModel):
    date_from: IsoDate
    date_to: IsoDate
    currency: CurrencyCode
    rows: list[BalanceRow]
    totals: BalanceAmounts
    balanced: bool
    warnings: list[str]


class LedgerLineOut(ResponseModel):
    entry_date: IsoDate
    number: str
    journal_code: str
    label: str
    reference: str
    partner_ref: str | None
    debit: DecimalStr
    credit: DecimalStr
    balance: DecimalStr


class LedgerAccountOut(ResponseModel):
    code: str
    name: str
    opening_balance: DecimalStr
    total_debit: DecimalStr
    total_credit: DecimalStr
    closing_balance: DecimalStr
    lines: list[LedgerLineOut]


class GeneralLedgerOut(ResponseModel):
    date_from: IsoDate
    date_to: IsoDate
    currency: CurrencyCode
    accounts: list[LedgerAccountOut]


class StatementLineOut(ResponseModel):
    code: str
    label: str
    level: int
    value: DecimalStr


class StatementOut(ResponseModel):
    code: str
    title: str
    status: str
    date_from: IsoDate | None
    date_to: IsoDate
    currency: CurrencyCode
    lines: list[StatementLineOut]
    balanced: bool | None
    warnings: list[str]
