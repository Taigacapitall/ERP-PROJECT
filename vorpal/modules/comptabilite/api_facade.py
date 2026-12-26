"""Façade d'API de la Comptabilité (brique I3) : types simples en entrée, dictionnaires en sortie.

La Plateforme l'atteint par typage structurel (``module.api``) sans rien importer d'ici (R1). Aucune règle
comptable nouvelle : tout calcul reste dans les services existants.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.security import User
from vorpal.modules.comptabilite.adapters.persistence import models as m
from vorpal.modules.comptabilite.domain.accounts import Account, Journal, JournalKind
from vorpal.modules.comptabilite.domain.entries import DraftEntry, DraftLine, PostedEntry
from vorpal.modules.comptabilite.errors import AccountingNotFoundError, AccountingValidationError
from vorpal.modules.comptabilite.ports.repositories import LedgerUnitOfWork
from vorpal.modules.comptabilite.services.accounting import AccountingService
from vorpal.modules.comptabilite.services.posting import locked_until

MAX_LEDGER_LINES = 5000


@dataclass(frozen=True)
class Field:
    name: str
    kind: str
    ops: frozenset[str]
    sortable: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Meta:
    version: int
    updated_at: datetime
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class Versioned:
    entity: Any
    meta: Meta


@dataclass(frozen=True)
class Listed:
    versioned: Versioned
    key: tuple[Any, ...]


@dataclass(frozen=True)
class ListResult:
    items: list[Listed]
    has_more: bool


class _SqlList:
    """Lecture paginée par curseur (D3) d'une table ``compta_*``."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        resource: str,
        model: Any,
        columns: dict[str, Any],
        fields: dict[str, Field],
        default_sort: tuple[tuple[str, bool], ...],
        convert: Callable[[Session, Any], tuple[dict[str, Any], Meta]],
    ) -> None:
        self.resource = resource
        self.default_sort = default_sort
        self._factory, self._model, self._columns = factory, model, columns
        self._fields, self._convert = fields, convert

    def fields(self) -> dict[str, Field]:
        return self._fields

    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, Any]] = (),
        after: Sequence[Any] | None = None,
        include_deleted: bool = False,
    ) -> ListResult:
        terms = list(sort) if sort else list(self.default_sort)
        if all(name != "id" for name, _ in terms):
            terms.append(("id", terms[-1][1]))
        stmt = select(self._model)
        for name, op, value in filters:
            column = self._columns[name]
            if op == "eq":
                stmt = stmt.where(column == value)
            elif op == "gte":
                stmt = stmt.where(column >= value)
            elif op == "lte":
                stmt = stmt.where(column <= value)
            else:  # startswith
                stmt = stmt.where(column.startswith(value, autoescape=True))
        if after is not None:
            branches = []
            for i, (name, desc) in enumerate(terms):
                column = self._columns[name]
                equal = [self._columns[n] == after[j] for j, (n, _) in enumerate(terms[:i])]
                branches.append(and_(*equal, column < after[i] if desc else column > after[i]))
            stmt = stmt.where(or_(*branches))
        stmt = stmt.order_by(
            *(self._columns[n].desc() if d else self._columns[n].asc() for n, d in terms)
        ).limit(limit + 1)
        with self._factory() as session:
            rows = list(session.scalars(stmt).all())
            items = []
            for row in rows[:limit]:
                entity, meta = self._convert(session, row)
                key = tuple(getattr(row, self._columns[n].key) for n, _ in terms)
                items.append(Listed(Versioned(entity, meta), key))
        return ListResult(items, len(rows) > limit)


def entry_dict(entry: PostedEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "number": entry.number,
        "journal_code": entry.journal_code,
        "entry_date": entry.entry_date,
        "fiscal_year": entry.fiscal_year,
        "currency": entry.currency,
        "company_currency": entry.company_currency,
        "exchange_rate": entry.exchange_rate,
        "kind": entry.kind.value,
        "label": entry.label,
        "reference": entry.reference,
        "reversal_of": entry.reversal_of,
        "reversed_by": entry.reversed_by,
        "total_debit": entry.total_debit,
        "total_credit": entry.total_credit,
        "lines": [asdict(line) for line in entry.lines],
    }


class AccountingApi:
    def __init__(
        self,
        service: AccountingService,
        uow_factory: Callable[[], LedgerUnitOfWork],
        sessions: sessionmaker[Session],
        company_currency: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._service = service
        self._uow = uow_factory
        self._sessions = sessions
        self._currency = company_currency
        self._clock = clock

    # ------------------------------------------------------------ listes
    def list_port(self, resource: str) -> _SqlList:
        return self._entries() if resource == "entries" else self._accounts()

    def _entries(self) -> _SqlList:
        e = m.EntryModel
        columns = {
            "id": e.id,
            "entry_date": e.entry_date,
            "number": e.number,
            "journal_code": e.journal_code,
            "fiscal_year": e.fiscal_year,
        }
        eq = frozenset({"eq"})
        fields = {
            "id": Field("id", "id", eq, True),
            "entry_date": Field("entry_date", "date", frozenset({"eq", "gte", "lte"}), True),
            "number": Field("number", "string", eq, True),
            "journal_code": Field("journal_code", "string", eq),
            "fiscal_year": Field("fiscal_year", "string", eq),
        }

        def convert(session: Session, row: m.EntryModel) -> tuple[dict[str, Any], Meta]:
            with self._uow() as uow:
                entry = uow.ledger.get_entry(row.id)
            assert entry is not None
            # Version 2 = extournée : le seul changement possible d'une écriture.
            return entry_dict(entry), Meta(2 if entry.reversed_by else 1, entry.posted_at)

        return _SqlList(
            self._sessions, "accounting_entries", e, columns, fields, (("entry_date", True),), convert
        )

    def _accounts(self) -> _SqlList:
        a = m.AccountModel
        fields = {
            "id": Field("id", "id", frozenset({"eq"}), True),
            "code": Field("code", "string", frozenset({"eq", "startswith"}), True),
        }
        epoch = datetime.fromisoformat("1970-01-01T00:00:00+00:00")  # aucun horodatage en base

        def convert(session: Session, row: m.AccountModel) -> tuple[dict[str, Any], Meta]:
            data = {
                "id": row.code,
                "code": row.code,
                "name": row.name,
                "reconcilable": row.reconcilable,
                "is_active": row.is_active,
            }
            return data, Meta(1, epoch)

        return _SqlList(
            self._sessions,
            "accounting_accounts",
            a,
            {"id": a.code, "code": a.code},
            fields,
            (("code", False),),
            convert,
        )

    # ------------------------------------------------------------ lectures
    def journals(self) -> dict[str, Any]:
        with self._uow() as uow:
            rows = uow.ledger.list_journals()
        return {
            "items": [
                {
                    "code": j.code,
                    "name": j.name,
                    "kind": j.kind.value,
                    "currency": j.currency,
                    "is_active": j.is_active,
                    "default_account": j.default_account,
                }
                for j in rows
            ]
        }

    def periods(self) -> dict[str, Any]:
        with self._uow() as uow:
            years = uow.ledger.list_fiscal_years()
            limit = locked_until(uow.ledger)
        return {
            "company_currency": self._currency,
            "locked_until": limit,
            "fiscal_years": [
                {"code": y.code, "start": y.start, "end": y.end, "status": y.status.value}
                for y in years
            ],
        }

    def entry(self, entry_id: str) -> dict[str, Any]:
        with self._uow() as uow:
            found = uow.ledger.get_entry(entry_id)
        if found is None:
            raise AccountingNotFoundError("Écriture introuvable.")
        return entry_dict(found)

    # ------------------------------------------------------------ écritures
    def post_entry(
        self,
        actor: User,
        *,
        entry_id: str,
        journal_code: str,
        entry_date: date,
        currency: str,
        exchange_rate: str | None,
        label: str,
        reference: str,
        lines: Sequence[dict[str, str | None]],
    ) -> dict[str, Any]:
        draft = DraftEntry(
            source_ref=f"manual:{entry_id}",
            journal_code=journal_code,
            entry_date=entry_date,
            currency=currency,
            exchange_rate=None if exchange_rate is None else Decimal(exchange_rate),
            label=label,
            reference=reference,
            lines=tuple(
                DraftLine(
                    account_code=str(ln["account_code"]),
                    debit=Decimal(ln["debit"] or "0"),
                    credit=Decimal(ln["credit"] or "0"),
                    label=ln["label"] or "",
                    partner_ref=ln["partner_ref"],
                )
                for ln in lines
            ),
        )
        try:
            posted = self._service.post_entry(actor, draft)
        except IntegrityError:  # course sur la même référence : le rejeu rend l'écriture gagnante
            posted = self._service.post_entry(actor, draft)
        return entry_dict(posted)

    def reverse_entry(
        self, actor: User, entry_id: str, *, on_date: date | None, reason: str
    ) -> dict[str, Any]:
        return entry_dict(
            self._service.reverse_entry(actor, entry_id, on_date=on_date, reason=reason)
        )

    # ------------------------------------------------------------ administration
    def add_account(self, actor: User, *, code: str, name: str, reconcilable: bool) -> dict[str, Any]:
        account = Account(code=code, name=name, reconcilable=reconcilable)
        self._service.add_account(actor, account)
        return {"id": code, **asdict(account)}

    def add_journal(
        self,
        actor: User,
        *,
        code: str,
        name: str,
        kind: str,
        currency: str | None,
        default_account: str | None,
    ) -> dict[str, Any]:
        try:
            journal_kind = JournalKind(kind)
        except ValueError as exc:
            raise AccountingValidationError("Type de journal inconnu.") from exc
        journal = Journal(code, name, journal_kind, currency, True, default_account)
        self._service.add_journal(actor, journal)
        return {**asdict(journal), "kind": journal_kind.value}

    def create_fiscal_year(self, actor: User, year: int) -> dict[str, Any]:
        self._service.create_fiscal_year(actor, year)
        return self.periods()

    def lock_until(self, actor: User, day: date) -> dict[str, Any]:
        self._service.lock_until(actor, day)
        return self.periods()

    def close_fiscal_year(self, actor: User, code: str) -> dict[str, Any]:
        closing = self._service.close_fiscal_year(actor, code)
        return {"code": code, "closing_entry_id": None if closing is None else closing.id}

    # ------------------------------------------------------------ états
    def trial_balance(self, actor: User, date_from: date, date_to: date) -> dict[str, Any]:
        report = self._service.trial_balance(actor, date_from, date_to)
        names = (
            "opening_debit",
            "opening_credit",
            "period_debit",
            "period_credit",
            "closing_debit",
            "closing_credit",
        )
        return {
            "date_from": date_from,
            "date_to": date_to,
            "currency": self._currency,
            "rows": [asdict(row) for row in report.rows],
            "totals": {name: getattr(report, f"total_{name}") for name in names},
            "balanced": report.is_balanced,
            "warnings": list(report.warnings),
        }

    def general_ledger(
        self, actor: User, date_from: date, date_to: date, prefix: str | None
    ) -> dict[str, Any]:
        report = self._service.general_ledger(actor, date_from, date_to, prefix=prefix)
        if sum(len(a.lines) for a in report.accounts) > MAX_LEDGER_LINES:
            raise AccountingValidationError(
                "Grand livre trop volumineux : réduisez la période ou précisez un préfixe de compte."
            )
        return {
            "date_from": date_from,
            "date_to": date_to,
            "currency": self._currency,
            "accounts": [
                {
                    "code": a.code,
                    "name": a.name,
                    "opening_balance": a.opening_balance,
                    "total_debit": a.total_debit,
                    "total_credit": a.total_credit,
                    "closing_balance": a.closing_balance,
                    "lines": [asdict(line) for line in a.lines],
                }
                for a in report.accounts
            ],
        }

    def _statement(self, statement: Any, balanced: bool | None) -> dict[str, Any]:
        return {
            "code": statement.code,
            "title": statement.title,
            "status": statement.status,
            "date_from": statement.date_from,
            "date_to": statement.date_to,
            "currency": self._currency,
            "lines": [asdict(line) for line in statement.lines],
            "balanced": balanced,
            "warnings": list(statement.warnings),
        }

    def balance_sheet(self, actor: User, as_of: date) -> dict[str, Any]:
        statement = self._service.balance_sheet(actor, as_of)
        return self._statement(statement, statement.value("BZ") == statement.value("DZ"))

    def income_statement(self, actor: User, date_from: date, date_to: date) -> dict[str, Any]:
        return self._statement(self._service.income_statement(actor, date_from, date_to), None)
