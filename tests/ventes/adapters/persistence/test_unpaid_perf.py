"""D4 / Ventes : mesure des impayes sur 100 000 factures (optionnelle : `VORPAL_D4_PERF=1`, a lancer avec `-s`)."""

from __future__ import annotations

import os
import random
import statistics
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import insert

from tests.ventes.d3_world import World
from vorpal.modules.ventes.adapters.persistence.models import InvoiceLineModel, SalesInvoiceModel
from vorpal.modules.ventes.ports.queries import FILTER_OVERDUE

pytestmark = pytest.mark.skipif(not os.environ.get("VORPAL_D4_PERF"), reason="VORPAL_D4_PERF non defini (mesure optionnelle)")

TOTAL = 100_000
BUDGET_MS = 200.0  # cahier §7.2 : page de 50 avec filtres < 200 ms (a confirmer sur le VPS)


def _seed(world: World) -> list[str]:
    customers = [world.customer(f"Client {i:03d}") for i in range(200)]
    rng = random.Random(4)
    today = date(2026, 12, 4)
    now = datetime(2026, 12, 4, tzinfo=UTC)
    rows: list[dict[str, object]] = []
    lines: list[dict[str, object]] = []
    for index in range(TOTAL):
        due = today - timedelta(days=rng.randint(-60, 700))
        kind = rng.random()  # 90 % soldees, 4 % partielles, 6 % impayees : les impayes sont epars
        paid = Decimal("116.00") if kind < 0.90 else Decimal("50.00") if kind < 0.94 else Decimal("0.00")
        rows.append({
            "id": f"inv-{index:06d}", "customer_id": rng.choice(customers), "invoice_date": due - timedelta(days=30),
            "due_date": due, "currency": "USD", "invoice_type": "vente", "number": f"FAC-{index:06d}",
            "status": "VALIDATED", "total_ttc": Decimal("116.00"), "paid_amount": paid,
            "version": 1, "updated_at": now,
        })
        lines.append({  # le domaine exige au moins une ligne par facture
            "invoice_id": f"inv-{index:06d}", "line_order": 0, "item_code": None, "designation": "Prestation",
            "quantity": Decimal("1"), "unit_price_ht": Decimal("100.00"), "currency": "USD",
            "discount_percent": Decimal("0"), "tax_group": "A", "vat_rate": Decimal("0.16"),
            "is_out_of_scope": False, "order_line_id": None,
        })
    with world.engine.begin() as conn:
        for start in range(0, TOTAL, 5000):
            conn.execute(insert(SalesInvoiceModel), rows[start:start + 5000])
            conn.execute(insert(InvoiceLineModel), lines[start:start + 5000])
    return customers


def _timed(call: Callable[[], object]) -> float:
    start = time.perf_counter()
    call()
    return (time.perf_counter() - start) * 1000


def test_first_pages_of_unpaid_within_budget(world: World) -> None:
    customers = _seed(world)
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    cursor = q.list(limit=200, sort=[("due_date", True)]).items[-1].key
    scenarios = {
        "tous les impayes, page 1": lambda: q.list(limit=50),
        "impayes echus, page 1": lambda: q.list(limit=50, filters=[(FILTER_OVERDUE, "eq", True)]),
        "un client": lambda: q.list(limit=50, filters=[("customer_id", "eq", customers[7])]),
        "page suivante (curseur apres 200 elements)": lambda: q.list(limit=50, after=cursor, sort=[("due_date", True)]),
    }
    for name, call in scenarios.items():
        samples = sorted(_timed(call) for _ in range(15))
        p95 = samples[int(0.95 * (len(samples) - 1))]
        print(f"[D4 perf {world.dialect}] {name}: mediane {statistics.median(samples):.1f} ms, p95 {p95:.1f} ms")
        if world.dialect == "postgresql":
            assert p95 < BUDGET_MS, f"{name}: p95 {p95:.1f} ms >= {BUDGET_MS} ms"
