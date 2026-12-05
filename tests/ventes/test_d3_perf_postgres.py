"""D3 / Performance (PostgreSQL reel) : liste de 50 factures avec filtres sur 100 000 factures < 200 ms.

Cible du cahier v1.1 §7.2. Mesure la couche donnees (SQL + hydratation des 50 factures et de leurs lignes) :
ni HTTP, ni authentification, ni serialisation JSON. Machine de mesure : celle qui execute le test, PAS
le VPS cible (a mesurer avant validation, cf. cahier). Les temps mesures sont affiches avec `pytest -s`.
"""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import event, text

from tests.ventes.d3_world import World
from vorpal.modules.ventes.ports.queries import FilterValue, KeyValue

INVOICES = 100_000
CUSTOMERS = 300
BUDGET_MS = 200.0
RUNS = 30


@pytest.fixture
def big(world: World) -> World:
    if world.dialect != "postgresql":
        pytest.skip("mesure de performance : PostgreSQL uniquement")
    with world.engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO ventes_customers (id, name, contacts_json, payment_terms_days, payment_terms_label,"
            " preferred_currency, is_active, version, updated_at)"
            " SELECT 'c' || g, 'Client ' || g, '[]', 30, 'Net 30 jours', 'USD', true, 1, now()"
            f" FROM generate_series(1, {CUSTOMERS}) g"
        ))
        conn.execute(text(
            "INSERT INTO ventes_invoices (id, customer_id, invoice_date, due_date, currency, invoice_type, number,"
            " status, total_ht, total_vat, total_ttc, paid_amount, version, updated_at)"
            " SELECT 'i' || g, 'c' || (1 + g % " + str(CUSTOMERS) + "),"
            " date '2024-01-01' + (g * 7919 % 1095), date '2024-01-01' + (g * 7919 % 1095) + 30, 'USD', 'vente',"
            " CASE WHEN g % 10 < 3 THEN 'FA-' || lpad(g::text, 7, '0') END,"
            " CASE WHEN g % 10 < 3 THEN 'VALIDATED' ELSE 'DRAFT' END,"
            " 10, 0, 10, 0, 1, now() - (g || ' seconds')::interval"
            f" FROM generate_series(1, {INVOICES}) g"
        ))
        conn.execute(text(
            "INSERT INTO ventes_invoice_lines (invoice_id, line_order, designation, quantity, unit_price_ht, currency,"
            " discount_percent, tax_group, vat_rate, is_out_of_scope)"
            f" SELECT 'i' || g, 0, 'Prestation', 1, 10, 'USD', 0, 'A', 0, false FROM generate_series(1, {INVOICES}) g"
        ))
    with world.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ANALYZE"))
    return world


def measure(call: Callable[[], Any]) -> tuple[float, float, Any]:
    call()  # echauffement (plans, cache)
    samples: list[float] = []
    result: Any = None
    for _ in range(RUNS):
        start = time.perf_counter()
        result = call()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    return statistics.median(samples), samples[int(len(samples) * 0.95) - 1], result


def test_50_invoices_with_filters_on_100k_rows_under_200ms(big: World) -> None:
    q = big.q.invoices
    assert big.engine.connect().execute(text("SELECT count(*) FROM ventes_invoices")).scalar_one() == INVOICES

    def first_page(filters: Sequence[tuple[str, str, FilterValue]] = (), sort: Sequence[tuple[str, bool]] = ()) -> Any:
        return q.list(limit=50, filters=filters, sort=sort)

    deep_key: Sequence[KeyValue]
    with big.engine.connect() as conn:
        row = conn.execute(text(
            "SELECT invoice_date, id FROM ventes_invoices ORDER BY invoice_date DESC, id ASC OFFSET 50000 LIMIT 1"
        )).one()
    deep_key = (row.invoice_date, row.id)

    scenarios: dict[str, Callable[[], Any]] = {
        "sans filtre (tri par defaut)": lambda: first_page(),
        "statut + periode": lambda: first_page(
            [("status", "eq", "VALIDATED"), ("invoice_date", "gte", date(2025, 1, 1)), ("invoice_date", "lt", date(2026, 1, 1))]
        ),
        "client + tri par echeance": lambda: first_page([("customer_id", "eq", "c42")], [("due_date", True)]),
        "recherche de numero (contient)": lambda: first_page([("number", "contains", "FA-000")]),
        "numero rare (pire cas : parcours quasi complet)": lambda: first_page([("number", "contains", "00012")]),
        "page profonde (50 000e ligne)": lambda: q.list(limit=50, after=deep_key),
        "modifiees depuis (synchronisation)": lambda: first_page(
            [("updated_at", "gt", datetime(2020, 1, 1, tzinfo=UTC))], [("updated_at", False)]
        ),
    }
    report: dict[str, dict[str, float]] = {}
    for name, call in scenarios.items():
        p50, p95, page = measure(call)
        if "rare" in name:
            assert 0 < len(page.items) < 50, name  # peu de correspondances : tout l'index est parcouru
        else:
            assert len(page.items) == 50, name
        report[name] = {"p50_ms": round(p50, 1), "p95_ms": round(p95, 1)}
    print("\nMESURES D3 (100 000 factures, PostgreSQL local, 30 executions) :\n" + json.dumps(report, indent=2, ensure_ascii=False))
    for name, figures in report.items():
        assert figures["p95_ms"] < BUDGET_MS, f"{name} : p95 {figures['p95_ms']} ms >= {BUDGET_MS} ms"


def test_default_sort_uses_the_index_without_sorting(big: World) -> None:
    captured: list[tuple[str, Any]] = []

    def grab(_conn: Any, _cur: Any, statement: str, parameters: Any, _ctx: Any, _many: bool) -> None:
        if statement.lstrip().upper().startswith("SELECT") and "ventes_invoices" in statement and "LIMIT" in statement.upper():
            captured.append((statement, parameters))

    event.listen(big.engine, "before_cursor_execute", grab)
    try:
        big.q.invoices.list(limit=50, filters=[("status", "eq", "VALIDATED")])
    finally:
        event.remove(big.engine, "before_cursor_execute", grab)
    statement, params = captured[0]
    with big.engine.connect() as conn:
        plan = conn.exec_driver_sql("EXPLAIN " + statement, params).scalars().all()
    text_plan = "\n".join(plan)
    assert "ix_ventes_invoices_invoice_date_id" in text_plan, text_plan
    assert "Sort" not in text_plan, text_plan  # l'ordre vient de l'index : aucun tri en memoire


def test_a_deep_cursor_costs_the_same_as_the_first_page(big: World) -> None:
    """Contrairement a OFFSET, le curseur par cle ne relit pas les lignes deja servies."""
    first = big.q.invoices.list(limit=50)
    keys: list[Sequence[KeyValue]] = [first.items[-1].key]
    for _ in range(100):  # 5 000 lignes plus loin
        keys.append(big.q.invoices.list(limit=50, after=keys[-1]).items[-1].key)
    shallow, _, _ = measure(lambda: big.q.invoices.list(limit=50, after=keys[0]))
    deep, _, _ = measure(lambda: big.q.invoices.list(limit=50, after=keys[-1]))
    assert deep < max(shallow * 3, 20.0), (shallow, deep)
