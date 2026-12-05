"""D3 / Ventes : lecture paginee par curseur (keyset), filtres types, tri autorise, securite SQL."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, inspect

from tests.ventes.d3_world import World
from vorpal.modules.ventes.domain.errors import SalesValidationError
from vorpal.modules.ventes.ports.queries import (
    MAX_LIMIT,
    FilterValue,
    KeyValue,
    ListQueries,
)


def traverse(
    queries: ListQueries[Any],
    limit: int,
    *,
    sort: Sequence[tuple[str, bool]] = (),
    filters: Sequence[tuple[str, str, FilterValue]] = (),
) -> list[str]:
    ids: list[str] = []
    after: Sequence[KeyValue] | None = None
    while True:
        page = queries.list(limit=limit, sort=sort, filters=filters, after=after)
        ids.extend(item.versioned.entity.id for item in page.items)
        if not page.has_more:
            return ids
        after = page.items[-1].key


def seed_customers(world: World, names: Sequence[str]) -> list[str]:
    return [world.customer(name) for name in names]


NAMES = ["dupont", "martin", "dupont", "bakari", "martin", "dupont", "kasai", "bakari", "dupont", "zola", "martin", "alpha"]


# ------------------------------------------------------------------ parcours
def test_full_traversal_without_duplicate_or_gap_even_with_equal_sort_values(world: World) -> None:
    created = set(seed_customers(world, NAMES * 2))  # 24 clients, beaucoup de noms identiques
    q = world.q.customers
    one_page = traverse(q, MAX_LIMIT)
    assert len(one_page) == len(created) == len(set(one_page))
    for limit in (1, 2, 5, 7, 24, 25):
        assert traverse(q, limit) == one_page  # meme ordre quelle que soit la taille de page
    names = []
    for entity_id in one_page:
        found = q.get_versioned(entity_id)
        assert found is not None
        names.append(found.entity.name)
    assert names == sorted(names)


def test_first_last_and_empty_pages(world: World) -> None:
    q = world.q.customers
    empty = q.list(limit=10)
    assert empty.items == () and empty.has_more is False
    seed_customers(world, ["a", "b", "c"])
    first = q.list(limit=2)
    assert len(first.items) == 2 and first.has_more is True
    last = q.list(limit=2, after=first.items[-1].key)
    assert len(last.items) == 1 and last.has_more is False
    exact = q.list(limit=3)
    assert len(exact.items) == 3 and exact.has_more is False  # pas de page fantome
    assert q.list(limit=2, after=last.items[-1].key).items == ()


@pytest.mark.parametrize("bad", [0, -1, MAX_LIMIT + 1, 10_000])
def test_limit_bounds_are_enforced(world: World, bad: int) -> None:
    with pytest.raises(SalesValidationError):
        world.q.customers.list(limit=bad)


def test_limit_extremes_are_accepted(world: World) -> None:
    seed_customers(world, ["a", "b"])
    assert len(world.q.customers.list(limit=1).items) == 1
    assert len(world.q.customers.list(limit=MAX_LIMIT).items) == 2


def test_descending_and_multi_key_sort_with_ties(world: World) -> None:
    cid = world.customer("c")
    days = [date(2026, 12, 1), date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 3), date(2026, 12, 2)]
    for d in days * 3:
        world.draft(cid, invoice_date=d)
    q = world.q.invoices
    default = traverse(q, 4)  # tri par defaut : date decroissante
    assert len(default) == len(set(default)) == 15
    dates = []
    for invoice_id in default:
        found = q.get_versioned(invoice_id)
        assert found is not None
        dates.append(found.entity.invoice_date)
    assert dates == sorted(dates, reverse=True)
    mixed = traverse(q, 4, sort=[("invoice_date", False), ("due_date", True)])
    assert len(mixed) == len(set(mixed)) == 15
    assert traverse(q, 15, sort=[("invoice_date", False), ("due_date", True)]) == mixed


# ------------------------------------------------------------------ ajouts / modifications pendant la pagination
def test_insertions_during_pagination_do_not_duplicate_or_skip(world: World) -> None:
    ids = seed_customers(world, ["b1", "b2", "b3", "b4", "b5", "b6"])
    q = world.q.customers
    first = q.list(limit=3)
    seen = [i.versioned.entity.id for i in first.items]
    before = world.customer("a-avant")  # trie AVANT le curseur : invisible (comportement documente)
    after_one = world.customer("z-apres")  # trie APRES le curseur : vu exactement une fois
    rest = traverse_from(q, first.items[-1].key, 2)
    assert before not in rest and rest.count(after_one) == 1
    everything = seen + rest
    assert len(everything) == len(set(everything))
    assert set(ids) <= set(everything)


def traverse_from(queries: ListQueries[Any], after: Sequence[KeyValue], limit: int) -> list[str]:
    ids: list[str] = []
    cursor: Sequence[KeyValue] | None = after
    while True:
        page = queries.list(limit=limit, after=cursor)
        ids.extend(i.versioned.entity.id for i in page.items)
        if not page.has_more:
            return ids
        cursor = page.items[-1].key


def test_modifying_a_non_sort_field_during_pagination_keeps_exactly_once(world: World) -> None:
    ids = seed_customers(world, ["a", "b", "c", "d", "e", "f"])
    q = world.q.customers
    first = q.list(limit=2)
    world.cs.deactivate_customer(world.actor, ids[4])  # champ hors tri, element encore a venir
    rest = traverse_from(q, first.items[-1].key, 2)
    assert rest.count(ids[4]) == 1
    all_ids = [i.versioned.entity.id for i in first.items] + rest
    assert len(all_ids) == len(set(all_ids)) == 6


def test_soft_deleted_item_disappears_from_later_pages(world: World) -> None:
    cid = world.customer("c")
    drafts = [world.draft(cid, invoice_date=date(2026, 12, 1 + i)) for i in range(6)]
    q = world.q.invoices
    first = q.list(limit=2)
    world.inv.delete_draft(world.actor, drafts[0])  # le plus ancien : encore a venir (tri decroissant)
    rest = traverse_from(q, first.items[-1].key, 2)
    assert drafts[0] not in rest and len(rest) == 3


# ------------------------------------------------------------------ filtres
def test_filters_valid_and_combined(world: World) -> None:
    world.cs.create_customer(world.actor, name="Societe Kasai", nif="A111")
    world.cs.create_customer(world.actor, name="Mwamba & fils", nif="A222")
    off = world.cs.create_customer(world.actor, name="Kasai Negoce", nif="B333")
    world.cs.deactivate_customer(world.actor, off.id)
    q = world.q.customers

    def names(filters: Sequence[tuple[str, str, FilterValue]]) -> list[str]:
        return [i.versioned.entity.name for i in q.list(limit=50, filters=filters).items]

    assert names([("name", "contains", "kasai")]) == ["Kasai Negoce", "Societe Kasai"]  # insensible a la casse
    assert names([("name", "startswith", "mwa")]) == ["Mwamba & fils"]
    assert names([("nif", "eq", "A111")]) == ["Societe Kasai"]
    assert names([("nif", "in", ("A111", "B333"))]) == ["Kasai Negoce", "Societe Kasai"]
    assert names([("nif", "ne", "A111"), ("is_active", "eq", True)]) == ["Mwamba & fils"]
    assert names([("name", "contains", "kasai"), ("is_active", "eq", False)]) == ["Kasai Negoce"]
    assert names([("preferred_currency", "eq", "USD")]) != []
    assert names([("preferred_currency", "eq", "CDF")]) == []


def test_like_wildcards_are_literals(world: World) -> None:
    world.customer("100% pur")
    world.customer("a_b")
    world.customer("axb")
    q = world.q.customers
    assert [i.versioned.entity.name for i in q.list(limit=9, filters=[("name", "contains", "%")]).items] == ["100% pur"]
    assert [i.versioned.entity.name for i in q.list(limit=9, filters=[("name", "contains", "a_b")]).items] == ["a_b"]


def test_date_and_datetime_filters(world: World) -> None:
    cid = world.customer("c")
    for day in (1, 5, 10, 20):
        world.draft(cid, invoice_date=date(2026, 12, day))
    q = world.q.invoices

    def got(filters: Sequence[tuple[str, str, FilterValue]]) -> int:
        return len(q.list(limit=50, filters=filters).items)

    assert got([("invoice_date", "gte", date(2026, 12, 5)), ("invoice_date", "lt", date(2026, 12, 20))]) == 2
    assert got([("invoice_date", "eq", date(2026, 12, 10))]) == 1
    past = datetime.now(UTC) - timedelta(hours=1)
    future = datetime.now(UTC) + timedelta(hours=1)
    assert got([("updated_at", "gt", past)]) == 4
    assert got([("updated_at", "gt", future)]) == 0
    assert got([("status", "eq", "DRAFT")]) == 4
    assert got([("status", "ne", "DRAFT")]) == 0


@pytest.mark.parametrize(
    "bad",
    [
        ("total_ttc", "eq", "1"),  # champ montant : interdit
        ("deleted_at", "eq", "x"),  # colonne technique
        ("version", "eq", "1"),
        ("nom; DROP TABLE ventes_customers", "eq", "x"),
        ("name", "regex", "x"),  # operateur inconnu
        ("name", "gt", "x"),  # operateur non autorise sur ce champ
        ("name", "eq", 12),  # mauvais type
        ("is_active", "eq", "true"),  # booleen attendu
        ("preferred_currency", "eq", "XYZ"),  # hors enumeration
        ("name", "in", ()),  # liste vide
        ("name", "in", tuple(str(i) for i in range(51))),  # trop de valeurs
        ("name", "eq", ""),
    ],
)
def test_invalid_filters_are_rejected(world: World, bad: Any) -> None:
    with pytest.raises(SalesValidationError):
        world.q.customers.list(limit=5, filters=[bad])


def test_invalid_filter_types_on_dates(world: World) -> None:
    q = world.q.invoices
    bad_filters: list[tuple[str, str, Any]] = [
        ("invoice_date", "eq", "2026-12-01"),
        ("invoice_date", "eq", datetime(2026, 12, 1)),
        ("invoice_date", "contains", date(2026, 12, 1)),
    ]
    for bad in bad_filters:
        with pytest.raises(SalesValidationError):
            q.list(limit=5, filters=[bad])


def test_sort_on_forbidden_columns_is_rejected(world: World) -> None:
    for field in ("total_ttc", "number", "deleted_at", "nom; DROP TABLE x", "nif"):
        with pytest.raises(SalesValidationError):
            world.q.customers.list(limit=5, sort=[(field, False)])
    with pytest.raises(SalesValidationError):
        world.q.customers.list(limit=5, sort=[("name", False), ("name", True)])


def test_sql_injection_attempts_are_inert(world: World) -> None:
    attack = "x'; DROP TABLE ventes_customers; --"
    victim = world.customer(attack)
    world.customer("normal")
    q = world.q.customers
    hit = q.list(limit=10, filters=[("name", "eq", attack)]).items
    assert [i.versioned.entity.id for i in hit] == [victim]
    assert q.list(limit=10, filters=[("name", "contains", "' OR '1'='1")]).items == ()
    assert q.list(limit=10, filters=[("name", "in", ("' OR 1=1 --", "normal"))]).items[0].versioned.entity.name == "normal"
    assert "ventes_customers" in inspect(world.engine).get_table_names()
    assert len(q.list(limit=10).items) == 2


# ------------------------------------------------------------------ curseur invalide
@pytest.mark.parametrize("after", [(), ("a",), ("a", "b", "c"), (1, "x"), (None, "x")])
def test_malformed_cursor_keys_are_rejected(world: World, after: Any) -> None:
    seed_customers(world, ["a", "b"])
    with pytest.raises(SalesValidationError):
        world.q.customers.list(limit=5, after=after)


def test_cursor_with_wrong_types_for_date_sort_is_rejected(world: World) -> None:
    with pytest.raises(SalesValidationError):
        world.q.invoices.list(limit=5, after=("2026-12-01", "id"))


# ------------------------------------------------------------------ contenu hydrate et requetes
def test_payments_and_invoices_are_fully_hydrated(world: World) -> None:
    cid = world.customer("c")
    iid = world.draft(cid)
    pid = world.pay(cid)
    inv = world.q.invoices.get_versioned(iid)
    pay = world.q.payments.get_versioned(pid)
    assert inv is not None and len(inv.entity.lines) == 1
    assert pay is not None and pay.entity.amount.amount == 5
    listed = world.q.invoices.list(limit=5).items[0].versioned
    assert listed.entity == inv.entity and listed.meta.version == 1


def test_a_page_of_invoices_costs_two_statements_not_n_plus_one(world: World) -> None:
    cid = world.customer("c")
    for _ in range(20):
        world.draft(cid)
    count = {"n": 0}

    def counter(*_a: object) -> None:
        count["n"] += 1

    event.listen(world.engine, "before_cursor_execute", counter)
    try:
        page = world.q.invoices.list(limit=20)
    finally:
        event.remove(world.engine, "before_cursor_execute", counter)
    assert len(page.items) == 20
    assert count["n"] == 2  # une requete d'en-tetes, une requete de lignes (IN)


def test_updated_at_sort_key_roundtrips_as_aware_datetime(world: World) -> None:
    seed_customers(world, ["a", "b", "c", "d"])
    q = world.q.customers
    first = q.list(limit=2, sort=[("updated_at", True)])
    assert isinstance(first.items[0].key[0], datetime) and first.items[0].key[0].tzinfo is not None
    got = traverse(q, 2, sort=[("updated_at", True)])
    assert len(got) == len(set(got)) == 4


def test_two_databases_never_mix_data(world: World, tmp_path: Any) -> None:
    """Chaque entreprise a sa propre base : une requete ne voit que la sienne."""
    from sqlalchemy import create_engine

    from tests.ventes.d3_world import start_world

    other_engine = create_engine(f"sqlite:///{tmp_path / 'autre.db'}")
    other = start_world(other_engine, "sqlite")
    world.customer("chez-A")
    other.customer("chez-B")
    assert [i.versioned.entity.name for i in world.q.customers.list(limit=9).items] == ["chez-A"]
    assert [i.versioned.entity.name for i in other.q.customers.list(limit=9).items] == ["chez-B"]
    other_engine.dispose()
    assert uuid.UUID(world.q.customers.list(limit=1).items[0].versioned.entity.id)
