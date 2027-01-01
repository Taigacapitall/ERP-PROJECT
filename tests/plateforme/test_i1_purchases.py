"""I1 : parcours Achats par l'API réelle, droits, isolation."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.orm import Session as Db

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, READER_A, World, build_app
from tests.plateforme.test_api_ventes import Session, key
from vorpal.plateforme.api.modules.achats import router
from vorpal.plateforme.api.modules.stock import router as stock_router
from vorpal.plateforme.api.schemas import purchases as out
from vorpal.plateforme.control.models import Entreprise

box = aw.box
strategy = aw.strategy
world = aw.world
P = "/purchases"


@pytest.fixture
def app(world: World) -> FastAPI:
    with Db(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["achats", "stock"]
        db.commit()
    for company_id in (world.company_a, world.company_b):
        world.runtime.invalidate(company_id)
    return build_app(world, router, stock_router)


def post(api: Session, path: str, body: Any = None) -> Any:
    return api.post(P + path, body, key())


def make_order(
    api: Session, quantity: str = "10", currency: str = "USD", stocked: bool = True,
    item_code: str = "ART1",
) -> dict[str, Any]:
    supplier = str(uuid.uuid4())
    created = post(api, "/suppliers", {"id": supplier, "name": "Fournisseur " + supplier[:6], "nif": "A123"})
    assert created.status_code == 201, created.text
    order = post(api, "/orders", {
        "id": str(uuid.uuid4()), "supplier_id": supplier, "order_date": "2026-11-29", "currency": currency,
        "lines": [{"item_code": item_code, "designation": "Câble", "quantity": quantity, "unit_price_ht": "5.00",
                   "stocked": stocked}],
    })
    assert order.status_code == 201, order.text
    return order.json()


def receipt(order: dict[str, Any], quantity: str) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "receipt_date": "2026-11-29",
            "lines": [{"order_line_id": order["lines"][0]["line_id"], "quantity": quantity}]}


def invoice(order: dict[str, Any], quantity: str, reference: str = "F-1", **extra: Any) -> dict[str, Any]:
    return {"id": str(uuid.uuid4()), "purchase_order_id": order["id"], "reference": reference,
            "invoice_date": "2026-11-29",
            "lines": [{"order_line_id": order["lines"][0]["line_id"], "quantity": quantity}], **extra}


def test_full_flow_partial_receipt_invoice_and_debts(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    for code, currency in (("ART1", "USD"), ("ART2", "CDF")):
        item = {"code": code, "name": code, "currency": currency}
        assert admin.post("/stock/items", item).status_code == 201
    order = make_order(admin)
    assert post(admin, f"/orders/{order['id']}/receipts", receipt(order, "1")).status_code == 409  # brouillon
    assert post(admin, f"/orders/{order['id']}/confirm").json()["status"] == "CONFIRMED"
    first = receipt(order, "4")
    headers = key()
    one = admin.post(f"{P}/orders/{order['id']}/receipts", first, headers)
    assert one.status_code == 201, one.text
    out.ReceiptOut.model_validate(one.json())
    again = admin.post(f"{P}/orders/{order['id']}/receipts", first, headers)
    same_id_new_key = post(admin, f"/orders/{order['id']}/receipts", first)
    assert again.json() == one.json() and same_id_new_key.json()["number"] == one.json()["number"]
    state = admin.get(f"{P}/orders/{order['id']}").json()
    assert state["status"] == "PARTIALLY_RECEIVED" and state["lines"][0]["quantity_received"] == "4"

    assert post(admin, "/invoices", invoice(order, "5")).status_code == 409  # plus que reçu
    dear = invoice(order, "1")
    dear["lines"][0]["unit_price_ht"] = "6.00"
    assert post(admin, "/invoices", dear).status_code == 409
    recorded = post(admin, "/invoices", invoice(order, "4"))
    assert recorded.status_code == 201, recorded.text
    body = out.SupplierInvoiceOut.model_validate(recorded.json())
    assert recorded.json()["total_ttc"] == "23.20" and str(body.due_date) == "2026-12-29"
    assert post(admin, "/invoices", invoice(order, "1", "F-2")).status_code == 409  # tout est facturé
    assert post(admin, f"/orders/{order['id']}/receipts", receipt(order, "7")).status_code == 409  # excédent
    assert post(admin, f"/orders/{order['id']}/receipts", receipt(order, "6")).status_code == 201
    assert post(admin, "/invoices", invoice(order, "6", "F-1")).status_code == 409  # référence déjà saisie

    cdf = make_order(admin, "2", "CDF", item_code="ART2")
    post(admin, f"/orders/{cdf['id']}/confirm")
    post(admin, f"/orders/{cdf['id']}/receipts", receipt(cdf, "2"))
    post(admin, "/invoices", invoice(cdf, "2"))
    debts = admin.get(f"{P}/debts").json()["items"]
    assert sorted((d["currency"], d["total_ttc"]) for d in debts) == [("CDF", "11.60"), ("USD", "23.20")]
    assert post(admin, f"/invoices/{recorded.json()['id']}/cancel").json()["status"] == "CANCELLED"
    assert [d["currency"] for d in admin.get(f"{P}/debts").json()["items"]] == ["CDF"]
    assert post(admin, "/invoices", invoice(order, "4", "F-3")).status_code == 201  # quantité libérée

    for path, page in (("/suppliers", out.SupplierPage), ("/orders", out.PurchaseOrderPage),
                       ("/invoices", out.SupplierInvoicePage)):
        first_page = admin.get(f"{P}{path}?limit=1").json()
        page.model_validate(first_page)
        rest = admin.get(f"{P}{path}?limit=1&cursor={first_page['next_cursor']}").json()
        assert rest["items"] and rest["items"][0]["id"] != first_page["items"][0]["id"]


def test_inactive_supplier_cannot_be_confirmed(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    order = make_order(admin)
    assert post(admin, f"/suppliers/{order['supplier_id']}/deactivate").status_code == 200
    assert post(admin, f"/orders/{order['id']}/confirm").status_code >= 400
    assert admin.get(f"{P}/orders/{order['id']}").json()["status"] == "DRAFT"


def test_permissions_and_isolation(app: FastAPI) -> None:
    admin, reader = Session(app, ADMIN_A), Session(app, READER_A)
    order = make_order(admin)
    assert reader.get(f"{P}/orders/{order['id']}").status_code == 200
    for path in (f"/orders/{order['id']}/confirm", "/invoices/x/cancel", f"/suppliers/{order['supplier_id']}/deactivate"):
        assert post(reader, path).status_code == 403
    assert post(reader, "/invoices", invoice(order, "1")).status_code == 403
    assert post(reader, f"/orders/{order['id']}/receipts", receipt(order, "1")).status_code == 403
    assert Session(app, NOBODY_A).get(f"{P}/suppliers").status_code == 403
    other = Session(app, ADMIN_B)
    assert other.get(f"{P}/orders/{order['id']}").status_code == 404
    assert other.get(f"{P}/suppliers").json()["items"] == []


def received(api: Session, currency: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    order = make_order(api, currency=currency)
    post(api, f"/orders/{order['id']}/confirm")
    body, headers = receipt(order, "4"), key()
    assert api.post(f"{P}/orders/{order['id']}/receipts", body, headers).status_code == 201
    return order, body, headers


def test_receipt_enters_stock_once(app: FastAPI) -> None:
    """I1-2 : par le bus, sans import entre modules ; le rejeu ne double rien."""
    admin = Session(app, ADMIN_A)
    assert admin.post("/stock/items", {"code": "ART1", "name": "Câble", "currency": "USD"}).status_code == 201
    admin.post("/stock/warehouses", {"code": "MAIN", "name": "Principal"})  # 409 s'il existe déjà
    order, body, headers = received(admin, "USD")
    path = f"{P}/orders/{order['id']}/receipts"
    assert admin.post(path, body, headers).status_code == 201
    assert post(admin, f"/orders/{order['id']}/receipts", body).status_code == 201
    movements = admin.get("/stock/movements").json()["items"]
    assert [(m["item_code"], m["quantity_delta"].split(".")[0]) for m in movements] == [("ART1", "4")], movements


def test_unknown_article_blocks_the_receipt(app: FastAPI) -> None:
    """ADR-054 amendé : plus de réception validée sans mouvement."""
    admin = Session(app, ADMIN_A)
    order = make_order(admin)
    post(admin, f"/orders/{order['id']}/confirm")
    assert post(admin, f"/orders/{order['id']}/receipts", receipt(order, "4")).status_code == 409
    assert admin.get(f"{P}/orders/{order['id']}").json()["status"] == "CONFIRMED"
    assert admin.get("/stock/movements").json()["items"] == []

