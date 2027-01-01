"""Session 1, correction 3 : la TVA est un choix par ligne, jamais 16 % imposé."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import ADMIN_A
from tests.plateforme.test_api_ventes import Session
from tests.plateforme.test_i1_purchases import app as achats_app
from tests.plateforme.test_i1_purchases import make_order, post

box = aw.box
strategy = aw.strategy
world = aw.world
app = achats_app


def order_with(api: Session, supplier: str, **line: Any) -> Any:
    base = {"item_code": "ART1", "designation": "Câble", "quantity": "10", "unit_price_ht": "5"}
    return post(api, "/orders", {"id": str(uuid.uuid4()), "supplier_id": supplier,
                                 "order_date": "2026-11-29", "currency": "USD",
                                 "lines": [{**base, **line}]})


def test_each_choice_sets_the_rate_and_is_kept(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    supplier = make_order(admin)["supplier_id"]
    for code, vat in (("standard_16", "8.00"), ("exempt", "0.00"), ("out_of_scope", "0.00")):
        order = order_with(admin, supplier, vat_code=code)
        assert order.status_code == 201, order.text
        assert (order.json()["total_vat"], order.json()["lines"][0]["vat_code"]) == (vat, code)
    assert order_with(admin, supplier, vat_code="inconnu").status_code == 422
    assert order_with(admin, supplier, vat_code="exempt", vat_rate="0.16").status_code == 422


def test_choices_are_listed_as_to_validate_with_prefill(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    supplier = make_order(admin)["supplier_id"]
    assert order_with(admin, supplier, vat_code="exempt").status_code == 201
    found = admin.get("/purchases/catalog").json()
    assert found["vat_status"] == "A_VALIDER"
    assert [c["code"] for c in found["vat_choices"]] == ["standard_16", "exempt", "out_of_scope"]
    assert found["item_vat"]["ART1"] == "exempt" and found["supplier_vat"][supplier] == "exempt"
