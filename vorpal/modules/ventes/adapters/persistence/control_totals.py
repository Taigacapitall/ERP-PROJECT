"""F4 : recalcul GLOBAL des totaux Ventes, écrit volontairement à part de ``aggregates.py``.

Il n'appelle ni le lecteur de F2 ni le projecteur : une erreur de calcul dans l'un ne se retrouve pas
dans l'autre. Les RÈGLES métier restent les mêmes (factures émises, avoirs, solde ouvert, paiements
enregistrés) ; les noms de mesures et les statuts sont les seules choses partagées.
Les montants sont du texte en base : toutes les sommes se font ici en ``Decimal``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.engine import Connection

from vorpal.modules.ventes.adapters.persistence.models import PaymentModel, SalesInvoiceModel
from vorpal.modules.ventes.domain.invoices import InvoiceStatus
from vorpal.modules.ventes.domain.payments import PaymentStatus
from vorpal.modules.ventes.ports.aggregates import (
    COLLECTED,
    CREDIT_HT,
    CREDIT_TTC,
    RECEIVABLE,
    SALES_HT,
    SALES_TTC,
)

_PAGE = 1000
_ZERO = Decimal("0")
Slot = tuple[str, date, str]  # (mesure, jour, devise)


def _usable(day: Any, currency: Any, *amounts: Any) -> bool:
    return (
        type(day) is date
        and isinstance(currency, str)
        and len(currency) == 3
        and currency.isalpha()
        and currency.isupper()
        and all(
            isinstance(a, Decimal) and a.is_finite() and a == a.quantize(Decimal("0.0001"))
            for a in amounts
        )
    )


def control_totals(conn: Connection) -> tuple[list[tuple[str, date, str, Decimal, int]], int]:
    """(totaux par mesure, jour et devise ; nombre de pièces émises impossibles à compter)."""
    totals: defaultdict[Slot, list[Any]] = defaultdict(lambda: [_ZERO, 0])
    unreadable = 0

    def add(measure: str, day: date, currency: str, amount: Decimal) -> None:
        slot = totals[measure, day, currency]
        slot[0] += amount
        slot[1] += 1

    found = inspect(conn)
    paged = {"yield_per": _PAGE}
    if found.has_table(SalesInvoiceModel.__tablename__):
        m = SalesInvoiceModel
        issued = (
            m.status.in_((InvoiceStatus.VALIDATED.value, InvoiceStatus.CERTIFIED.value)),
            m.deleted_at.is_(None),
        )
        credited: defaultdict[str | None, Decimal] = defaultdict(lambda: _ZERO)
        credits = select(m.original_invoice_id, m.total_ttc).where(
            *issued, m.original_invoice_id.is_not(None)
        )
        for original, total in conn.execute(credits.execution_options(**paged)):
            if total is not None:
                credited[original] += total
        documents = select(
            m.id, m.invoice_type, m.invoice_date, m.due_date, m.currency,
            m.total_ht, m.total_ttc, m.paid_amount,
        ).where(*issued)
        for row in conn.execute(documents.execution_options(**paged)):
            if not _usable(row.invoice_date, row.currency, row.total_ht, row.total_ttc):
                unreadable += 1
                continue
            if row.invoice_type == "avoir":
                add(CREDIT_HT, row.invoice_date, row.currency, row.total_ht)
                add(CREDIT_TTC, row.invoice_date, row.currency, row.total_ttc)
                continue
            add(SALES_HT, row.invoice_date, row.currency, row.total_ht)
            add(SALES_TTC, row.invoice_date, row.currency, row.total_ttc)
            open_balance = row.total_ttc - credited.get(row.id, _ZERO) - (row.paid_amount or _ZERO)
            if open_balance > _ZERO:
                if _usable(row.due_date, row.currency, open_balance):
                    add(RECEIVABLE, row.due_date, row.currency, open_balance)
                else:
                    unreadable += 1
    if found.has_table(PaymentModel.__tablename__):
        p = PaymentModel
        payments = select(p.payment_date, p.currency, p.amount).where(
            p.status == PaymentStatus.RECORDED.value, p.deleted_at.is_(None)
        )
        for paid in conn.execute(payments.execution_options(**paged)):
            if _usable(paid.payment_date, paid.currency, paid.amount):
                add(COLLECTED, paid.payment_date, paid.currency, paid.amount)
            else:
                unreadable += 1
    return [(m_, d, c, a, n) for (m_, d, c), (a, n) in totals.items()], unreadable
