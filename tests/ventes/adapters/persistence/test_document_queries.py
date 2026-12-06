"""D5 / Ventes : lecture paginee des devis et des commandes, version reelle, migration v3.

Memes garanties que D3 pour clients/paiements/factures : tri et filtres en SQL, curseur (keyset), aucune
requete N+1. Execute sur SQLite et, si `VORPAL_TEST_DATABASE_URL` est definie, sur PostgreSQL.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text

from tests.ventes.d3_world import World
from vorpal.core import Currency, Money
from vorpal.modules.ventes.adapters.persistence.migrations import (
    MIGRATIONS,
    add_sync_columns_v3,
    create_schema_v1,
)
from vorpal.modules.ventes.domain.errors import SalesValidationError
from vorpal.modules.ventes.ports.queries import OP_EQ, OP_IN
from vorpal.modules.ventes.services.common import LineInput


def _lines(price: str = "10") -> list[LineInput]:
    return [
        LineInput(
            designation="Prestation",
            quantity=Decimal("1"),
            unit_price_ht=Money(Decimal(price), Currency.USD),
            tax_group="A",
        )
    ]


def _quote(world: World, customer_id: str, day: date) -> str:
    assert world.ventes.quote_service is not None
    return world.ventes.quote_service.create_quote(
        world.actor,
        customer_id=customer_id,
        valid_until=date(2027, 12, 31),  # apres l'horloge du monde de test (2026-12-04) : jamais expire
        lines=_lines(),
        quote_date=day,
    ).id


def _order(world: World, customer_id: str, day: date) -> str:
    assert world.ventes.order_service is not None
    return world.ventes.order_service.create_order(
        world.actor, customer_id=customer_id, lines=_lines(), order_date=day
    ).id


def _docs(world: World) -> Any:
    assert world.ventes.doc_queries is not None
    return world.ventes.doc_queries


def test_module_exposes_document_queries_and_api(world: World) -> None:
    assert world.ventes.doc_queries is not None
    assert world.ventes.api is not None


def test_quotes_are_paginated_by_keyset_in_default_order(world: World) -> None:
    customer = world.customer("Alpha")
    ids = [_quote(world, customer, date(2026, 11, d)) for d in range(1, 6)]
    port = _docs(world).quotes
    first = port.list(limit=2)
    assert first.has_more is True
    assert [i.versioned.entity.id for i in first.items] == [ids[4], ids[3]]  # date decroissante
    second = port.list(limit=2, after=first.items[-1].key)
    assert [i.versioned.entity.id for i in second.items] == [ids[2], ids[1]]
    third = port.list(limit=2, after=second.items[-1].key)
    assert [i.versioned.entity.id for i in third.items] == [ids[0]]
    assert third.has_more is False


def test_quotes_load_their_lines_with_the_page(world: World) -> None:
    customer = world.customer("Alpha")
    _quote(world, customer, date(2026, 11, 1))
    item = _docs(world).quotes.list(limit=10).items[0]
    assert len(item.versioned.entity.lines) == 1
    assert item.versioned.meta.version == 1


def test_orders_are_paginated_and_filtered_by_status_and_customer(world: World) -> None:
    alpha, beta = world.customer("Alpha"), world.customer("Beta")
    a1 = _order(world, alpha, date(2026, 11, 1))
    _order(world, beta, date(2026, 11, 2))
    port = _docs(world).orders
    only_alpha = port.list(limit=10, filters=[("customer_id", OP_EQ, alpha)])
    assert [i.versioned.entity.id for i in only_alpha.items] == [a1]
    drafts = port.list(limit=10, filters=[("status", OP_IN, ("DRAFT",))])
    assert len(drafts.items) == 2
    assert port.list(limit=10, filters=[("status", OP_EQ, "CONFIRMED")]).items == ()


def test_unknown_filter_and_sort_fields_are_refused(world: World) -> None:
    port = _docs(world).quotes
    with pytest.raises(SalesValidationError):
        port.list(limit=5, filters=[("converted_order_id", OP_EQ, "x")])
    with pytest.raises(SalesValidationError):
        port.list(limit=5, sort=[("customer_id", False)])
    with pytest.raises(SalesValidationError):
        port.list(limit=5, filters=[("status", OP_EQ, "INCONNU")])


def test_a_quote_version_is_really_incremented_on_each_save(world: World) -> None:
    customer = world.customer("Alpha")
    quote_id = _quote(world, customer, date(2026, 11, 1))
    port = _docs(world).quotes
    assert port.get_versioned(quote_id).meta.version == 1
    assert world.ventes.quote_service is not None
    world.ventes.quote_service.send_quote(world.actor, quote_id)
    after_send = port.get_versioned(quote_id)
    assert after_send.meta.version == 2
    assert after_send.entity.status.value == "SENT"
    world.ventes.quote_service.accept_quote(world.actor, quote_id)
    assert port.get_versioned(quote_id).meta.version == 3


def test_an_order_version_is_really_incremented_on_each_save(world: World) -> None:
    customer = world.customer("Alpha")
    order_id = _order(world, customer, date(2026, 11, 1))
    port = _docs(world).orders
    assert port.get_versioned(order_id).meta.version == 1
    assert world.ventes.order_service is not None
    world.ventes.order_service.confirm_order(world.actor, order_id)
    assert port.get_versioned(order_id).meta.version == 2


def test_get_versioned_returns_none_for_an_unknown_id(world: World) -> None:
    assert _docs(world).quotes.get_versioned("absent") is None
    assert _docs(world).orders.get_versioned("absent") is None


def test_migration_v3_is_registered_and_idempotent() -> None:
    assert MIGRATIONS[3] is add_sync_columns_v3
    engine = create_engine("sqlite:///:memory:")
    try:
        create_schema_v1(engine)  # modeles actuels : colonnes deja presentes
        add_sync_columns_v3(engine)
        add_sync_columns_v3(engine)
        for table in ("ventes_quotes", "ventes_orders"):
            names = {c["name"] for c in inspect(engine).get_columns(table)}
            assert {"version", "updated_at", "deleted_at"} <= names
    finally:
        engine.dispose()


def test_migration_v3_upgrades_a_legacy_schema_without_losing_rows() -> None:
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as conn:
            for table in ("ventes_quotes", "ventes_orders"):
                conn.execute(text(f"CREATE TABLE {table} (id VARCHAR(64) PRIMARY KEY, number VARCHAR(64))"))
                conn.execute(text(f"INSERT INTO {table} (id, number) VALUES ('x1', 'N-1')"))
            # colonnes de dates attendues par les index de la migration
            conn.execute(text("ALTER TABLE ventes_quotes ADD COLUMN quote_date DATE"))
            conn.execute(text("ALTER TABLE ventes_orders ADD COLUMN order_date DATE"))
        add_sync_columns_v3(engine)
        with engine.connect() as conn:
            for table in ("ventes_quotes", "ventes_orders"):
                row = conn.execute(text(f"SELECT id, version, deleted_at FROM {table}")).one()
                assert (row.id, row.version, row.deleted_at) == ("x1", 1, None)
    finally:
        engine.dispose()
