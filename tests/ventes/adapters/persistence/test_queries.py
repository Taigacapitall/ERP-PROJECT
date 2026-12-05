"""D4 / Ventes : lecture paginee des impayes, equivalente a `InvoiceQueryService` (SQLite et PostgreSQL)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import event, update

from tests.ventes.d3_world import NOW, World
from vorpal.core import Currency, Money
from vorpal.modules.ventes.adapters.persistence import queries as sql_queries
from vorpal.modules.ventes.adapters.persistence.models import SalesInvoiceModel
from vorpal.modules.ventes.domain.errors import SalesValidationError
from vorpal.modules.ventes.domain.invoices import InvoiceStatus
from vorpal.modules.ventes.domain.payments import PaymentMethod
from vorpal.modules.ventes.ports.queries import (
    FILTER_AS_OF,
    FILTER_OVERDUE,
    MAX_LIMIT,
    FilterValue,
    KeyValue,
    UnpaidInvoice,
    UnpaidQueries,
)
from vorpal.modules.ventes.services.invoice_queries import InvoiceView

AS_OF = date(2026, 12, 4)  # date de l'horloge du monde de test (NOW)


def usd(amount: str) -> Money:
    return Money(Decimal(amount), Currency.USD)


# ------------------------------------------------------------------ jeu de donnees
def issue(world: World, customer_id: str, price: str, *, due: date, invoice_date: date | None = None) -> str:
    draft = world.inv.create_draft(
        world.actor, customer_id=customer_id, due_date=due, lines=(world.line(price),),
        invoice_date=invoice_date or date(2026, 9, 1),
    )
    return world.classic.issue_invoice(world.actor, draft.id).id


def pay(world: World, customer_id: str, invoice_id: str, amount: str) -> None:
    world.classic.record_payment(
        world.actor, customer_id=customer_id, amount=usd(amount), method=PaymentMethod.CASH,
        allocations=[(invoice_id, usd(amount))],
    )


def net_due(world: World, invoice_id: str) -> Money:
    assert world.ventes.query_service is not None
    return world.ventes.query_service.get_invoice(world.actor, invoice_id, as_of=AS_OF).net_due


def certify(world: World, invoice_id: str) -> None:
    with world.engine.begin() as conn:
        conn.execute(
            update(SalesInvoiceModel).where(SalesInvoiceModel.id == invoice_id).values(
                status="CERTIFIED", stamp_device_id="DEV", stamp_auth_code="AUTH", stamp_qr_code="QR",
                stamp_certified_at=NOW,
            )
        )


def scenario(world: World) -> dict[str, str]:
    alpha = world.customer("Alpha")
    beta = world.customer("Beta")
    ids: dict[str, str] = {}
    ids["unpaid_old"] = issue(world, alpha, "100", due=date(2026, 10, 1))
    ids["unpaid_recent"] = issue(world, beta, "50", due=date(2026, 11, 20))
    ids["twin_a"] = issue(world, alpha, "10", due=date(2026, 11, 1))  # meme echeance : depart par id
    ids["twin_b"] = issue(world, beta, "10", due=date(2026, 11, 1))
    ids["partial"] = issue(world, alpha, "80", due=date(2026, 11, 1))
    pay(world, alpha, ids["partial"], "30.00")
    ids["paid"] = issue(world, alpha, "60", due=date(2026, 11, 1))
    pay(world, alpha, ids["paid"], str(net_due(world, ids["paid"]).amount))
    ids["credited_partial"] = issue(world, beta, "100", due=date(2026, 11, 10))
    world.classic.credit_invoice(world.actor, ids["credited_partial"], reason="geste", lines=(world.line("40"),))
    ids["credited_all"] = issue(world, beta, "70", due=date(2026, 11, 1))
    world.classic.credit_invoice(world.actor, ids["credited_all"], reason="erreur")
    ids["settled_mixed"] = issue(world, beta, "100", due=date(2026, 11, 2))
    world.classic.credit_invoice(world.actor, ids["settled_mixed"], reason="geste", lines=(world.line("40"),))
    pay(world, beta, ids["settled_mixed"], str(net_due(world, ids["settled_mixed"]).amount))
    ids["not_due"] = issue(world, alpha, "20", due=date(2027, 1, 31))
    ids["due_today"] = issue(world, beta, "25", due=AS_OF)
    ids["draft"] = world.draft(alpha)
    ids["certified"] = issue(world, alpha, "90", due=date(2026, 10, 15))
    certify(world, ids["certified"])
    return ids


UNPAID = {"unpaid_old", "unpaid_recent", "twin_a", "twin_b", "partial", "credited_partial", "not_due", "due_today", "certified"}
OVERDUE = UNPAID - {"not_due", "due_today"}


def collect(
    queries: UnpaidQueries,
    limit: int,
    *,
    sort: Sequence[tuple[str, bool]] = (),
    filters: Sequence[tuple[str, str, FilterValue]] = (),
) -> list[UnpaidInvoice]:
    out: list[UnpaidInvoice] = []
    after: Sequence[KeyValue] | None = None
    while True:
        page = queries.list(limit=limit, sort=sort, filters=filters, after=after)
        out.extend(item.versioned.entity for item in page.items)
        if not page.has_more:
            return out
        after = page.items[-1].key


def as_tuple(view: InvoiceView | UnpaidInvoice) -> tuple[str, Decimal, Decimal, Decimal, int]:
    invoice = view.invoice
    return (invoice.id, view.credited.amount, view.paid.amount, view.net_due.amount, view.days_overdue)


# ------------------------------------------------------------------ equivalence avec InvoiceQueryService
def test_unpaid_equals_list_invoices_unpaid_only_for_issued_invoices(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.query_service is not None and world.ventes.unpaid is not None
    service = world.ventes.query_service
    reference = [
        view
        for status in (InvoiceStatus.VALIDATED, InvoiceStatus.CERTIFIED)
        for view in service.list_invoices(world.actor, unpaid_only=True, status=status, as_of=AS_OF)
    ]
    got = collect(world.ventes.unpaid, 3, filters=[(FILTER_AS_OF, "eq", AS_OF)])
    assert {as_tuple(v) for v in reference} == {as_tuple(u) for u in got}
    assert len(got) == len(reference) == len(UNPAID)
    assert {u.invoice.id for u in got} == {ids[n] for n in UNPAID}
    by_id = {u.invoice.id: u for u in got}
    for view in reference:  # nom du client et montants identiques, facture par facture
        assert by_id[view.invoice.id].customer_name == view.customer_name
        assert by_id[view.invoice.id].invoice == view.invoice


def test_overdue_equals_list_overdue(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.query_service is not None and world.ventes.unpaid is not None
    reference = world.ventes.query_service.list_overdue(world.actor, as_of=AS_OF)
    got = collect(world.ventes.unpaid, 2, filters=[(FILTER_AS_OF, "eq", AS_OF), (FILTER_OVERDUE, "eq", True)])
    assert {as_tuple(v) for v in reference} == {as_tuple(u) for u in got}
    assert {u.invoice.id for u in got} == {ids[n] for n in OVERDUE}
    days = [u.days_overdue for u in got]
    assert days == sorted(days, reverse=True) and all(d > 0 for d in days)  # meme ordre que list_overdue
    assert days == [v.days_overdue for v in reference]


def test_not_overdue_unpaid_invoices_have_zero_days(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    got = {u.invoice.id: u for u in collect(world.ventes.unpaid, 50)}
    assert got[ids["not_due"]].days_overdue == 0 and got[ids["due_today"]].days_overdue == 0
    assert got[ids["unpaid_old"]].days_overdue == (AS_OF - date(2026, 10, 1)).days


def test_excluded_invoices_never_appear(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    found = {u.invoice.id for u in collect(world.ventes.unpaid, 50)}
    for excluded in ("paid", "credited_all", "settled_mixed", "draft"):
        assert ids[excluded] not in found
    assert not {i.invoice.invoice_type for i in collect(world.ventes.unpaid, 50)} - {"vente"}  # jamais d'avoir


# ------------------------------------------------------------------ pagination
@pytest.mark.parametrize("sort", [(), (("due_date", True),), (("invoice_date", False), ("due_date", True))])
def test_traversal_is_identical_for_every_page_size(world: World, sort: Sequence[tuple[str, bool]]) -> None:
    scenario(world)
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    one_page = [u.invoice.id for u in collect(q, MAX_LIMIT, sort=sort)]
    assert len(one_page) == len(set(one_page)) == len(UNPAID)
    for limit in (1, 2, 3, 4, len(UNPAID), len(UNPAID) + 1):
        assert [u.invoice.id for u in collect(q, limit, sort=sort)] == one_page


def test_default_order_is_most_overdue_first_with_id_tiebreak(world: World) -> None:
    scenario(world)
    assert world.ventes.unpaid is not None
    got = collect(world.ventes.unpaid, 50)
    keys = [(u.invoice.due_date, u.invoice.id) for u in got]
    assert keys == sorted(keys)
    assert [u.days_overdue for u in got] == sorted((u.days_overdue for u in got), reverse=True)


def test_first_last_exact_and_empty_pages(world: World) -> None:
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    empty = q.list(limit=5)
    assert empty.items == () and empty.has_more is False
    scenario(world)
    first = q.list(limit=2)
    assert len(first.items) == 2 and first.has_more is True
    exact = q.list(limit=len(UNPAID))
    assert len(exact.items) == len(UNPAID) and exact.has_more is False  # pas de page fantome
    last = q.list(limit=len(UNPAID) - 1)
    after_last = q.list(limit=5, after=last.items[-1].key)
    assert len(after_last.items) == 1 and after_last.has_more is False


def test_keys_follow_the_requested_sort(world: World) -> None:
    scenario(world)
    assert world.ventes.unpaid is not None
    item = world.ventes.unpaid.list(limit=1).items[0]
    assert item.key == (item.versioned.entity.invoice.due_date, item.versioned.entity.invoice.id)
    assert item.versioned.meta.version >= 1


def test_multi_batch_scan_crosses_many_paid_invoices(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Impayes epars parmi des factures soldees : le parcours par lots ne saute ni ne duplique rien."""
    monkeypatch.setattr(sql_queries, "_SCAN_FIRST_BATCH", 2)
    monkeypatch.setattr(sql_queries, "_SCAN_BATCH", 4)
    customer = world.customer("Gamma")
    expected: list[str] = []
    for day in range(1, 23):
        invoice_id = issue(world, customer, "10", due=date(2026, 10, day))
        if day in (3, 9, 10, 17, 22):
            expected.append(invoice_id)
        else:
            pay(world, customer, invoice_id, str(net_due(world, invoice_id).amount))
    assert world.ventes.unpaid is not None
    for limit in (1, 2, 3, 10):
        assert [u.invoice.id for u in collect(world.ventes.unpaid, limit)] == expected


# ------------------------------------------------------------------ filtres et tri
def test_column_filters(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    empty_customer = world.cs.create_customer(world.actor, name="Delta").id  # sans facture

    def got(filters: Sequence[tuple[str, str, FilterValue]]) -> set[str]:
        return {u.invoice.id for u in collect(q, 4, filters=filters)}

    customer_alpha = next(u.invoice.customer_id for u in collect(q, 50) if u.invoice.id == ids["unpaid_old"])
    assert got([("customer_id", "eq", empty_customer)]) == set()
    assert ids["unpaid_old"] in got([("customer_id", "eq", customer_alpha)])
    assert got([("status", "eq", "CERTIFIED")]) == {ids["certified"]}
    with pytest.raises(SalesValidationError):  # brouillon : hors enumeration, jamais un impaye
        got([("status", "eq", "DRAFT")])
    window = got([("due_date", "gte", date(2026, 11, 1)), ("due_date", "lt", date(2026, 11, 20))])
    assert window == {ids["twin_a"], ids["twin_b"], ids["partial"], ids["credited_partial"]}
    assert got([("due_date", "eq", date(2026, 11, 1))]) == {ids["twin_a"], ids["twin_b"], ids["partial"]}
    assert got([("id", "in", (ids["twin_a"], ids["certified"]))]) == {ids["twin_a"], ids["certified"]}
    assert got([("currency", "eq", "USD")]) == {ids[n] for n in UNPAID}
    assert got([("currency", "eq", "CDF")]) == set()
    number = next(u.invoice.number for u in collect(q, 50) if u.invoice.id == ids["unpaid_old"])
    assert number is not None and ids["unpaid_old"] in got([("number", "startswith", number[:4])])


def test_computed_filters_change_the_reference_date(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid

    def overdue_on(day: date) -> set[str]:
        return {u.invoice.id for u in collect(q, 3, filters=[(FILTER_AS_OF, "eq", day), (FILTER_OVERDUE, "eq", True)])}

    assert overdue_on(date(2026, 10, 1)) == set()  # rien n'est echu avant la plus ancienne echeance
    assert overdue_on(date(2026, 10, 2)) == {ids["unpaid_old"]}
    assert overdue_on(date(2027, 3, 1)) == {ids[n] for n in UNPAID}
    late = collect(q, 50, filters=[(FILTER_AS_OF, "eq", date(2027, 3, 1))])
    assert {u.invoice.id: u.days_overdue for u in late}[ids["not_due"]] == (date(2027, 3, 1) - date(2027, 1, 31)).days
    assert {u.invoice.id for u in collect(q, 50, filters=[(FILTER_OVERDUE, "eq", False)])} == {ids[n] for n in UNPAID}


def test_default_reference_date_is_the_clock_day(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    with_default = collect(world.ventes.unpaid, 50, filters=[(FILTER_OVERDUE, "eq", True)])
    assert {u.invoice.id for u in with_default} == {ids[n] for n in OVERDUE}


@pytest.mark.parametrize(
    "bad",
    [
        ("total_ttc", "eq", "1"),  # montant : ni filtre ni tri
        ("paid_amount", "gt", "1"),
        ("invoice_type", "eq", "avoir"),  # toujours « vente »
        ("deleted_at", "eq", "x"),
        ("nom; DROP TABLE ventes_invoices", "eq", "x"),
        ("status", "eq", "REJECTED"),  # hors enumeration des impayes
        ("number", "regex", "x"),
        (FILTER_AS_OF, "gt", date(2026, 1, 1)),  # seul `eq`
        (FILTER_AS_OF, "eq", "2026-12-04"),  # date attendue
        (FILTER_OVERDUE, "eq", "true"),  # booleen attendu
        (FILTER_OVERDUE, "ne", True),
    ],
)
def test_invalid_filters_are_rejected(world: World, bad: Any) -> None:
    assert world.ventes.unpaid is not None
    with pytest.raises(SalesValidationError):
        world.ventes.unpaid.list(limit=5, filters=[bad])


def test_computed_filter_cannot_be_repeated(world: World) -> None:
    assert world.ventes.unpaid is not None
    with pytest.raises(SalesValidationError):
        world.ventes.unpaid.list(limit=5, filters=[(FILTER_AS_OF, "eq", AS_OF), (FILTER_AS_OF, "eq", AS_OF)])


@pytest.mark.parametrize("field", ["total_ttc", "number", "customer_id", "net_due", "days_overdue", FILTER_AS_OF, "x; DROP"])
def test_sort_on_forbidden_fields_is_rejected(world: World, field: str) -> None:
    assert world.ventes.unpaid is not None
    with pytest.raises(SalesValidationError):
        world.ventes.unpaid.list(limit=5, sort=[(field, False)])


@pytest.mark.parametrize("bad", [0, -1, MAX_LIMIT + 1])
def test_limit_bounds_are_enforced(world: World, bad: int) -> None:
    assert world.ventes.unpaid is not None
    with pytest.raises(SalesValidationError):
        world.ventes.unpaid.list(limit=bad)


@pytest.mark.parametrize("after", [(), ("a",), ("a", "b", "c"), ("2026-11-01", "x"), (None, "x")])
def test_malformed_cursor_keys_are_rejected(world: World, after: Any) -> None:
    scenario(world)
    assert world.ventes.unpaid is not None
    with pytest.raises(SalesValidationError):
        world.ventes.unpaid.list(limit=5, after=after)


def test_fields_are_declared_for_the_platform(world: World) -> None:
    assert world.ventes.unpaid is not None
    fields = world.ventes.unpaid.fields()
    assert {name for name, f in fields.items() if f.sortable} == {"id", "invoice_date", "due_date"}
    assert FILTER_AS_OF in fields and FILTER_OVERDUE in fields
    assert not {"total_ttc", "paid_amount", "net_due", "deleted_at", "invoice_type"} & set(fields)


# ------------------------------------------------------------------ une entite, couts SQL
def test_get_versioned(world: World) -> None:
    ids = scenario(world)
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    found = q.get_versioned(ids["partial"])
    assert found is not None and found.entity.id == ids["partial"]
    assert found.entity.paid.amount == Decimal("30.00") and found.entity.net_due.amount > 0
    for absent in (ids["paid"], ids["credited_all"], ids["draft"], "inconnu"):
        assert q.get_versioned(absent) is None


def test_statement_count_does_not_grow_with_the_number_of_invoices(world: World) -> None:
    assert world.ventes.unpaid is not None
    q = world.ventes.unpaid
    customer = world.customer("Epsilon")
    counts: list[int] = []
    for size in (5, 40):
        for _ in range(size):
            issue(world, customer, "10", due=date(2026, 10, 1))
        count = {"n": 0}

        def counter(*_a: object, c: dict[str, int] = count) -> None:
            c["n"] += 1

        event.listen(world.engine, "before_cursor_execute", counter)
        try:
            page = q.list(limit=size)
        finally:
            event.remove(world.engine, "before_cursor_execute", counter)
        assert len(page.items) == size
        counts.append(count["n"])
    assert counts[0] == counts[1] <= 8  # pas de N+1 : meme nombre de requetes pour 5 et pour 45 factures
