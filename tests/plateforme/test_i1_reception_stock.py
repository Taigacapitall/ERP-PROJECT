"""Session 1, correction 2 : une réception ne reste jamais validée sans son mouvement de stock."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, READER_A
from tests.plateforme.test_api_ventes import Session, key
from tests.plateforme.test_i1_purchases import app as achats_app
from tests.plateforme.test_i1_purchases import make_order, post, receipt
from vorpal.modules.achats.adapters.persistence.migrations import apply_achats_migrations

box = aw.box
strategy = aw.strategy
world = aw.world
app = achats_app
P = "/purchases"


def confirmed(api: Session, currency: str = "USD", **line: Any) -> dict[str, Any]:
    order = make_order(api, currency=currency, **line)
    assert post(api, f"/orders/{order['id']}/confirm").status_code == 200
    return order


def receive(api: Session, order: dict[str, Any], quantity: str = "4") -> Any:
    return post(api, f"/orders/{order['id']}/receipts", receipt(order, quantity))


def item(api: Session, code: str = "ART1", currency: str = "USD", **extra: Any) -> None:
    body = {"code": code, "name": code, "currency": currency, **extra}
    assert api.post("/stock/items", body).status_code == 201


def untouched(api: Session, order: dict[str, Any]) -> bool:
    state = api.get(f"{P}/orders/{order['id']}").json()
    return bool(state["status"] == "CONFIRMED" and not api.get("/stock/movements").json()["items"])


def test_main_warehouse_exists_as_soon_as_stock_is_active(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    codes = [w["code"] for w in admin.get("/stock/warehouses").json()["items"]]
    assert codes == ["MAIN"]


def test_missing_article_blocks_then_the_receipt_goes_through(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    order = confirmed(admin)
    body, headers = receipt(order, "4"), key()
    path = f"{P}/orders/{order['id']}/receipts"
    refused = admin.post(path, body, headers)
    assert_problem(refused, 409, "stock_item_missing")
    assert "ART1" in refused.json()["detail"] and untouched(admin, order)
    item(admin)
    assert admin.post(path, body, headers).status_code == 201  # même clé : le refus n'est pas rejoué
    moves = admin.get("/stock/movements").json()["items"]
    assert [m["item_code"] for m in moves] == ["ART1"]


def test_currency_quantity_and_disabled_records_block(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    item(admin, currency="CDF", quantity_decimals=0)
    wrong = confirmed(admin, "USD")
    assert_problem(receive(admin, wrong), 409, "stock_currency_mismatch")
    fine = confirmed(admin, "CDF")
    assert_problem(receive(admin, fine, "1.5"), 409, "stock_quantity_precision")
    assert admin.post("/stock/items/status", {"code": "ART1", "active": False}).status_code == 200
    assert_problem(receive(admin, fine), 409, "stock_item_inactive")
    assert admin.post("/stock/items/status", {"code": "ART1", "active": True}).status_code == 200
    assert admin.post("/stock/warehouses/status", {"code": "MAIN", "active": False}).status_code == 200
    assert_problem(receive(admin, fine), 409, "stock_warehouse_missing")
    assert untouched(admin, fine)
    # Un entrepôt désactivé volontairement n'est pas réactivé tout seul.
    assert admin.get("/stock/warehouses").json()["items"][0]["is_active"] is False


def test_services_are_not_stocked_and_never_block(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    order = confirmed(admin, stocked=False)
    assert order["lines"][0]["stocked"] is False
    assert receive(admin, order).status_code == 201
    assert admin.get("/stock/movements").json()["items"] == []


def test_mixed_receipt_moves_only_the_goods(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    item(admin)
    supplier = make_order(admin)["supplier_id"]
    goods = {"item_code": "ART1", "designation": "Câble", "quantity": "2", "unit_price_ht": "5"}
    service = {"item_code": "POSE", "designation": "Pose", "quantity": "1", "unit_price_ht": "9",
               "stocked": False}
    order = post(admin, "/orders", {"id": str(uuid.uuid4()), "supplier_id": supplier,
                                    "order_date": "2026-11-29", "currency": "USD",
                                    "lines": [goods, service]}).json()
    post(admin, f"/orders/{order['id']}/confirm")
    lines = [{"order_line_id": line["line_id"], "quantity": "1"} for line in order["lines"]]
    done = post(admin, f"/orders/{order['id']}/receipts",
                {"id": str(uuid.uuid4()), "receipt_date": "2026-11-29", "lines": lines})
    assert done.status_code == 201, done.text
    assert [m["item_code"] for m in admin.get("/stock/movements").json()["items"]] == ["ART1"]


def test_purchase_catalog_for_the_order_form(app: FastAPI) -> None:
    admin, reader = Session(app, ADMIN_A), Session(app, READER_A)
    item(admin)
    found = reader.get(f"{P}/catalog").json()
    assert found["stock_enabled"] is True and found["warehouse"] == "ok"
    assert [(i["code"], i["currency"], i["is_active"]) for i in found["items"]] == [("ART1", "USD", True)]


def test_an_existing_purchase_database_gains_the_column(engine: Engine) -> None:
    """Entreprise existante (schéma Achats v2) : les lignes déjà saisies restent « stockées »."""
    apply_achats_migrations(engine)
    table = "achats_purchase_order_lines"
    with engine.begin() as connection:  # ramène la base à la version 2
        connection.execute(text(f"ALTER TABLE {table} DROP COLUMN stocked"))
        connection.execute(
            text("UPDATE vorpal_schema_versions SET version = 2 WHERE module_name = 'achats'")
        )
    apply_achats_migrations(engine)
    assert "stocked" in {column["name"] for column in inspect(engine).get_columns(table)}
