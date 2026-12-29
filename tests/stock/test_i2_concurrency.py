"""I2 : courses réelles entre transactions (PostgreSQL seulement ; SQLite ne verrouille pas les lignes)."""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Callable, Iterator
from functools import partial
from typing import Any

import pytest
from sqlalchemy.orm import sessionmaker

from tests.stock.helpers import DAY, Env, build_env, usd
from vorpal.core.db import create_db_engine
from vorpal.modules.stock.adapters.persistence.migrations import apply_stock_migrations
from vorpal.modules.stock.adapters.persistence.unit_of_work import SqlStockUnitOfWork
from vorpal.modules.stock.domain.errors import StockConflictError
from vorpal.modules.stock.services.movements import QuantityLine, ReceiptLine

URL = os.environ.get("VORPAL_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="VORPAL_TEST_DATABASE_URL absent")
ROUNDS = 5


@pytest.fixture
def env() -> Iterator[Env]:
    # Schéma jetable : aucune table existante de la base visée n'est lue ni supprimée.
    url = URL.replace("postgresql://", "postgresql+psycopg://", 1)
    schema = f"i2_{uuid.uuid4().hex}"
    admin = create_db_engine(url)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    separator = "&" if "?" in url else "?"
    engine = create_db_engine(f"{url}{separator}options=-csearch_path%3D{schema}")
    apply_stock_migrations(engine)
    factory = sessionmaker(bind=engine)
    built = build_env(lambda: SqlStockUnitOfWork(factory))
    built.seed("A1", quantity_decimals=0)
    built.items.create_item(built.admin, "B2", "Article B2", quantity_decimals=0)
    yield built
    engine.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    admin.dispose()


def race(*calls: Callable[[], Any]) -> list[str]:
    """Lance les appels en même temps ; renvoie « ok » ou le nom de l'exception de chacun."""
    barrier, results = threading.Barrier(len(calls)), [""] * len(calls)

    def run(index: int) -> None:
        barrier.wait()
        try:
            calls[index]()
            results[index] = "ok"
        except Exception as exc:  # l'issue est justement ce qui est vérifié
            results[index] = type(exc).__name__

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def receive(env: Env, code: str, quantity: int, warehouse: str = "MAIN") -> None:
    env.movements.receive_stock(env.clerk, warehouse, DAY, [ReceiptLine(code, quantity, usd("2"))])


def issue(env: Env, code: str, quantity: int) -> None:
    env.movements.issue_stock(env.clerk, "MAIN", DAY, [QuantityLine(code, quantity)])


def test_two_simultaneous_issues_never_go_negative(env: Env) -> None:
    for _ in range(ROUNDS):
        receive(env, "A1", 10 - int(env.queries.on_hand(env.reader, "A1")))
        results = race(lambda: issue(env, "A1", 7), lambda: issue(env, "A1", 7))
        assert sorted(results) == ["StockConflictError", "ok"]
        assert env.queries.on_hand(env.reader, "A1") == 3


def test_double_validation_with_an_issue_in_the_middle(env: Env) -> None:
    for index in range(ROUNDS):
        receive(env, "A1", 10)
        receive(env, "B2", 10)
        sheet = f"C{index}"
        env.inventory.open_count(env.counter, sheet, "MAIN", DAY)
        for code in ("A1", "B2"):
            env.inventory.record_count(env.counter, sheet, code, "4")
        validate = partial(env.inventory.validate_count, env.counter, sheet)
        results = race(
            validate,
            validate,
            lambda: issue(env, "B2", 1),
        )
        assert sorted(results[:2]) == ["StockConflictError", "ok"], results
        assert results[2] == "ok", results  # aucun interblocage
        assert env.queries.on_hand(env.reader, "A1") == 4


def test_validation_and_cancellation_exclude_each_other(env: Env) -> None:
    for index in range(ROUNDS):
        receive(env, "A1", 5)
        sheet = f"X{index}"
        env.inventory.open_count(env.counter, sheet, "MAIN", DAY)
        env.inventory.record_count(env.counter, sheet, "A1", "1")
        results = race(
            partial(env.inventory.validate_count, env.counter, sheet),
            partial(env.inventory.cancel_count, env.counter, sheet),
        )
        assert sorted(results) == ["StockConflictError", "ok"], results
        status = env.queries.get_count(env.reader, sheet).status.value
        assert status == ("VALIDATED" if results[0] == "ok" else "CANCELLED")


def test_a_deactivated_warehouse_never_keeps_stock(env: Env) -> None:
    for index in range(ROUNDS):
        code = f"W{index}"
        env.warehouses.create_warehouse(env.admin, code, code)
        results = race(
            partial(receive, env, "A1", 1, code),
            partial(env.warehouses.deactivate_warehouse, env.admin, code),
        )
        assert sorted(results) == ["StockConflictError", "ok"], results
        active = env.queries.get_warehouse(env.reader, code).is_active
        stock = env.queries.get_level(env.reader, "A1", code).quantity
        assert active or stock == 0


def test_reference_is_unique(env: Env) -> None:
    line = [ReceiptLine("A1", 1, usd("2"))]
    env.movements.receive_stock(env.clerk, "MAIN", DAY, line, reference="R1")
    with pytest.raises(StockConflictError):
        env.movements.receive_stock(env.clerk, "MAIN", DAY, line, reference="R1")
