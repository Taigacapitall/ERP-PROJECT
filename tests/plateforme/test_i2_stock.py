"""I2 : parcours API du stock (vraies sessions, gardes D2, module réel par entreprise), sur PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session as Db

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, READER_A, World, build_app
from tests.plateforme.test_api_ventes import Session, key
from vorpal.modules.stock.adapters.persistence.migrations import apply_stock_migrations
from vorpal.plateforme.api.modules.stock import router
from vorpal.plateforme.api.schemas import stock as out
from vorpal.plateforme.control.models import Entreprise

box = aw.box
strategy = aw.strategy
world = aw.world

S = "/stock"


@pytest.fixture
def app(world: World) -> FastAPI:
    with Db(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["stock"]
        db.commit()
    for company_id in (world.company_a, world.company_b):
        world.runtime.invalidate(company_id)
    return build_app(world, router)


def today() -> str:
    return date.today().isoformat()


def setup(api: Session, code: str = "A1", threshold: str | None = "5") -> None:
    assert api.post(f"{S}/warehouses", {"code": "W1", "name": "Dépôt"}).status_code in (201, 409)
    body = {"code": code, "name": "Ciment", "quantity_decimals": 0, "reorder_threshold": threshold}
    assert api.post(f"{S}/items", body).status_code == 201


def movement(kind: str, quantity: str, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "kind": kind,
        "item_code": "A1",
        "warehouse_code": "W1",
        "movement_date": today(),
        "quantity": quantity,
        **extra,
    }
    if kind == "receipt":
        body.setdefault("unit_cost", "2.50")
    return body


def post(api: Session, body: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    return api.post(f"{S}/movements", body, headers=headers or key())


def on_hand(api: Session, code: str = "A1") -> str:
    items = api.get(f"{S}/items?filter[code][eq]={code}").json()["items"]
    return str(items[0]["on_hand"])


def open_count(api: Session) -> dict[str, Any]:
    body = {"id": str(uuid.uuid4()), "warehouse_code": "W1", "count_date": today()}
    response = api.post(f"{S}/counts", body, headers=key())
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_movements_alerts_and_idempotency(app: FastAPI) -> None:
    api = Session(app, ADMIN_A)
    setup(api)
    body, same = movement("receipt", "10"), key()
    first = post(api, body, same)
    assert first.status_code == 201, first.text
    out.MovementList.model_validate(first.json())
    assert post(api, body, same).json() == first.json()  # rejeu : pas de second mouvement
    assert_problem(post(api, body), 409, "stock_conflict_error")  # même identifiant, autre clé : refusé
    assert float(on_hand(api)) == 10
    assert_problem(post(api, movement("issue", "11")), 409, "insufficient_stock")
    assert post(api, movement("issue", "6")).status_code == 201
    alerts = api.get(f"{S}/alerts").json()
    out.AlertList.model_validate(alerts)
    assert [a["code"] for a in alerts["items"]] == ["A1"]
    page = api.get(f"{S}/movements?limit=1").json()
    out.MovementPage.model_validate(page)
    assert page["has_more"]
    rest = api.get(f"{S}/movements?limit=1&cursor={page['next_cursor']}").json()
    assert rest["items"][0]["id"] != page["items"][0]["id"]
    out.ItemPage.model_validate(api.get(f"{S}/items").json())


def test_item_currency_is_accepted(app: FastAPI) -> None:
    api = Session(app, ADMIN_A)
    for code, currency in (("USD1", "USD"), ("CDF1", "CDF")):
        response = api.post(f"{S}/items", {"code": code, "name": code, "currency": currency})
        assert response.status_code == 201, response.text
        assert response.json()["currency"] == currency


def test_transfer_threshold_and_deactivation(app: FastAPI) -> None:
    api = Session(app, ADMIN_A)
    setup(api)
    assert api.post(f"{S}/warehouses", {"code": "W2", "name": "Boutique"}).status_code == 201
    assert post(api, movement("receipt", "4")).status_code == 201
    assert post(api, movement("transfer", "3", to_warehouse_code="W2")).status_code == 201
    assert float(on_hand(api)) == 4
    assert_problem(api.post(f"{S}/items/status", {"code": "A1", "active": False}), 409, "stock_conflict_error")
    assert_problem(api.post(f"{S}/warehouses/status", {"code": "W2", "active": False}), 409, "stock_conflict_error")
    cleared = api.patch(f"{S}/items", {"code": "A1", "reorder_threshold": None})
    assert cleared.status_code == 200 and cleared.json()["reorder_threshold"] is None
    assert cleared.json()["name"] == "Ciment"  # les champs non envoyés ne bougent pas
    assert api.post(f"{S}/warehouses", {"code": "W3", "name": "Vide"}).status_code == 201
    assert api.post(f"{S}/warehouses/status", {"code": "W3", "active": False}).status_code == 200
    assert_problem(post(api, movement("receipt", "1", warehouse_code="W3")), 409, "stock_inactive")


def test_inventory_adjusts_by_movement_and_flags_later_movements(app: FastAPI) -> None:
    api = Session(app, ADMIN_A)
    setup(api)
    assert post(api, movement("receipt", "10")).status_code == 201
    count = open_count(api)
    out.CountOut.model_validate(count)
    assert post(api, movement("issue", "2")).status_code == 201  # pendant l'inventaire
    seen = api.get(f"{S}/counts/{count['id']}").json()
    assert seen["lines"][0]["moved"] is True
    line = {"item_code": "A1", "counted_quantity": "7"}
    assert api.post(f"{S}/counts/{count['id']}/lines", line).status_code == 200
    same = key()
    done = api.post(f"{S}/counts/{count['id']}/validate", {}, headers=same)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "VALIDATED" and done.json()["number"]
    assert api.post(f"{S}/counts/{count['id']}/validate", {}, headers=same).json() == done.json()
    assert_problem(api.post(f"{S}/counts/{count['id']}/validate", {}, headers=key()), 409, "stock_conflict_error")
    assert_problem(api.post(f"{S}/counts/{count['id']}/cancel", {}), 409, "stock_conflict_error")
    assert float(on_hand(api)) == 7
    moves = api.get(f"{S}/movements").json()["items"]
    assert [m["quantity_delta"] for m in moves if m["movement_type"] == "ADJUSTMENT"] == ["-1"]
    out.CountPage.model_validate(api.get(f"{S}/counts").json())


def test_rights_and_company_isolation(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    setup(admin)
    reader = Session(app, READER_A)
    assert reader.get(f"{S}/items").status_code == 200
    assert_problem(post(reader, movement("receipt", "1")), 403, "permission_denied")
    assert_problem(reader.post(f"{S}/warehouses", {"code": "X", "name": "X"}), 403, "permission_denied")
    assert_problem(Session(app, NOBODY_A).get(f"{S}/items"), 403, "permission_denied")
    other = Session(app, ADMIN_B)
    assert other.get(f"{S}/items").json()["items"] == []
    assert_problem(post(other, movement("receipt", "1")), 404, "stock_not_found_error")


def test_existing_company_needs_no_schema_change(app: FastAPI, world: World) -> None:
    api = Session(app, ADMIN_A)
    setup(api)
    assert post(api, movement("receipt", "3")).status_code == 201
    with world.runtime.acquire(world.company_a) as tenant:
        apply_stock_migrations(tenant.engine)  # rejouable, les données restent
    assert float(on_hand(api)) == 3
