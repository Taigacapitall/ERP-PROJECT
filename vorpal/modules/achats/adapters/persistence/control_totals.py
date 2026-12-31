"""F4 : recalcul global des dettes fournisseurs, à part du projecteur."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import inspect, select
from sqlalchemy.engine import Connection

from vorpal.modules.achats.adapters.persistence.models import SupplierInvoiceModel


def control_totals(conn: Connection) -> tuple[list[tuple[str, date, str, Decimal, int]], int]:
    if not inspect(conn).has_table(SupplierInvoiceModel.__tablename__):
        return [], 0
    m = SupplierInvoiceModel
    sums: defaultdict[tuple[date, str], tuple[Decimal, int]] = defaultdict(lambda: (Decimal("0"), 0))
    for day, currency, total in conn.execute(select(m.due_date, m.currency, m.total_ttc).where(m.status == "RECORDED")):
        amount, count = sums[day, currency]
        sums[day, currency] = (amount + total, count + 1)
    return [("achats.dettes", day, currency, amount, count) for (day, currency), (amount, count) in sorted(sums.items())], 0
