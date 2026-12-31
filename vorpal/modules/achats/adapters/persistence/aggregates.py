"""Agrégat des dettes fournisseurs (I1, F1) : total des factures non annulées, par échéance et devise."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.engine import Connection

from vorpal.modules.achats.adapters.persistence.models import SupplierInvoiceModel

PAYABLE = "achats.dettes"


@dataclass(frozen=True)
class Fact:
    measure: str
    day: date
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class Effect:
    facts: tuple[Fact, ...] = ()
    related: tuple[tuple[str, str], ...] = ()


class PayableReader:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def effect(self, entity_type: str, entity_id: str) -> Effect:
        m = SupplierInvoiceModel
        row = self._conn.execute(
            select(m.status, m.due_date, m.currency, m.total_ttc).where(m.id == entity_id)
        ).one_or_none()
        if row is None or row.status != "RECORDED":
            return Effect()
        return Effect((Fact(PAYABLE, row.due_date, row.currency, row.total_ttc),))


def build_payable_reader(conn: Connection) -> PayableReader:
    return PayableReader(conn)
