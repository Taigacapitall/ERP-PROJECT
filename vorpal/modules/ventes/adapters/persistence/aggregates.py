"""Lecture SQL des faits de vente pour les agrégats (F2), sur la connexion reçue.

Mêmes règles que les sources : ``InvoiceQueryService`` (solde net) et la liste des impayés (D4).
Les montants sont du texte en base : toutes les sommes se font ici en ``Decimal``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from vorpal.modules.ventes.adapters.persistence.models import (
    PaymentAllocationModel,
    PaymentModel,
    SalesInvoiceModel,
)
from vorpal.modules.ventes.domain.invoices import InvoiceStatus
from vorpal.modules.ventes.domain.payments import PaymentStatus
from vorpal.modules.ventes.ports.aggregates import (
    COLLECTED,
    CREDIT_HT,
    CREDIT_TTC,
    RECEIVABLE,
    SALES_HT,
    SALES_TTC,
    SalesAggregateReader,
    SalesEffect,
    SalesFact,
)

_ISSUED = (InvoiceStatus.VALIDATED.value, InvoiceStatus.CERTIFIED.value)
_ZERO = Decimal("0")


class _SqlSalesAggregateReader(SalesAggregateReader):
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def effect(self, entity_type: str, entity_id: str) -> SalesEffect:
        if entity_type == "invoice":
            return self._invoice(entity_id)
        if entity_type == "payment":
            return self._payment(entity_id)
        return SalesEffect()

    def _invoice(self, invoice_id: str) -> SalesEffect:
        m = SalesInvoiceModel
        row: Any = self._conn.execute(
            select(
                m.invoice_type, m.status, m.invoice_date, m.due_date, m.currency,
                m.total_ht, m.total_ttc, m.paid_amount, m.original_invoice_id, m.deleted_at,
            ).where(m.id == invoice_id)
        ).one_or_none()
        if row is None:
            return SalesEffect()
        credit_note = row.invoice_type == "avoir"
        # Un avoir modifie la créance de sa facture d'origine, qui n'est pas réécrite en base.
        related = (
            (("invoice", row.original_invoice_id),)
            if credit_note and row.original_invoice_id
            else ()
        )
        if row.deleted_at is not None or row.status not in _ISSUED:
            return SalesEffect(related=related)
        if row.total_ht is None or row.total_ttc is None:
            raise ValueError("Facture émise sans totaux figés.")

        def fact(measure: str, amount: Decimal) -> SalesFact:
            return SalesFact(measure, row.invoice_date, row.currency, amount)

        if credit_note:
            return SalesEffect(
                (fact(CREDIT_HT, row.total_ht), fact(CREDIT_TTC, row.total_ttc)), related
            )
        facts = [fact(SALES_HT, row.total_ht), fact(SALES_TTC, row.total_ttc)]
        credits: list[Any] = list(
            self._conn.execute(
                select(m.total_ttc).where(
                    m.original_invoice_id == invoice_id,
                    m.status.in_(_ISSUED),
                    m.deleted_at.is_(None),
                )
            ).scalars()
        )
        credited = sum((c for c in credits if c is not None), _ZERO)
        due = row.total_ttc - credited - (row.paid_amount or _ZERO)
        if due > 0:  # un solde négatif (à rembourser) n'est pas une créance
            facts.append(SalesFact(RECEIVABLE, row.due_date, row.currency, due))
        return SalesEffect(tuple(facts))

    def _payment(self, payment_id: str) -> SalesEffect:
        p, a = PaymentModel, PaymentAllocationModel
        row: Any = self._conn.execute(
            select(p.status, p.amount, p.currency, p.payment_date, p.deleted_at).where(
                p.id == payment_id
            )
        ).one_or_none()
        if row is None:
            return SalesEffect()
        invoices = self._conn.execute(
            select(a.invoice_id).where(a.payment_id == payment_id).distinct()
        ).scalars()
        related = tuple(("invoice", str(i)) for i in sorted(invoices))
        if row.deleted_at is not None or row.status != PaymentStatus.RECORDED.value:
            return SalesEffect(related=related)
        return SalesEffect(
            (SalesFact(COLLECTED, row.payment_date, row.currency, row.amount),), related
        )


def build_sales_aggregate_reader(conn: Connection) -> SalesAggregateReader:
    return _SqlSalesAggregateReader(conn)
