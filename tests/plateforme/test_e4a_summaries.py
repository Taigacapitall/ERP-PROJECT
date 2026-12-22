"""E4a : `invoice-summaries` et `tax-groups` (équivalence avec le détail, bornes, droits, isolation)."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, READER_A, World, build_app
from tests.plateforme.d3_world import activate_sales
from tests.plateforme.test_api_ventes import (
    Session,
    issued_invoice,
    key,
    make_customer,
    make_invoice_from_scratch,
)
from tests.plateforme.test_runtime import set_company
from vorpal.modules.ventes.api_facade import SalesApi
from vorpal.modules.ventes.api_summaries import display_state
from vorpal.modules.ventes.domain.invoices import InvoiceStatus
from vorpal.plateforme.api.modules.ventes import router as ventes_router

box = aw.box
strategy = aw.strategy
world = aw.world

FIELDS = ("customer_name", "label", "credited", "paid", "net_due", "days_overdue")


@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    return build_app(world, ventes_router)


@pytest.fixture
def admin(app: FastAPI) -> Session:
    return Session(app, ADMIN_A)


def summaries(s: Session, ids: list[str], **params: str) -> Any:
    return s.get("/invoice-summaries", params={"id": ids, **params})


def pay(s: Session, customer_id: str, invoice: dict[str, Any], amount: str) -> None:
    body = {
        "customer_id": customer_id,
        "amount": amount,
        "currency": invoice["currency"],
        "method": "CASH",
        "allocations": [{"invoice_id": invoice["id"], "amount": amount}],
    }
    response = s.post("/payments", body, headers=key())
    assert response.status_code == 201, response.text


def test_summary_equals_detail_in_every_reachable_state(admin: Session) -> None:
    customer = make_customer(admin)["id"]
    paid, partial, credited, cancelled, late = (issued_invoice(admin, customer) for _ in range(5))
    draft = make_invoice_from_scratch(admin, customer)
    pay(admin, customer, paid, admin.get(f"/invoices/{paid['id']}").json()["net_due"]["amount"])
    pay(admin, customer, partial, "10.00")
    line = {"designation": "Remise", "quantity": "1", "unit_price_ht": "10.00", "tax_group": "A"}
    note = admin.post(f"/invoices/{credited['id']}/credit-notes", {"reason": "geste", "lines": [line]}, headers=key())
    assert note.status_code in (200, 201), note.text
    done = admin.post(f"/invoices/{cancelled['id']}/cancel", {"reason": "erreur"})
    assert done.status_code == 200, done.text

    expected = {
        paid["id"]: "paid",
        partial["id"]: "issued",
        credited["id"]: "issued",
        cancelled["id"]: "cancelled",
        late["id"]: "issued",
        draft["id"]: "draft",
        note.json()["id"]: "credit_note",
    }
    response = summaries(admin, list(expected), as_of="2027-01-01")
    assert response.status_code == 200, response.text
    items = {item["id"]: item for item in response.json()["items"]}
    assert {i: item["display_state"] for i, item in items.items()} == expected
    for invoice_id, item in items.items():
        detail = admin.get(f"/invoices/{invoice_id}", params={"as_of": "2027-01-01"}).json()
        assert {f: item[f] for f in FIELDS} == {f: detail[f] for f in FIELDS}
        assert item["customer_id"] == detail["invoice"]["customer_id"]

    overdue = summaries(admin, [late["id"]], as_of="2027-03-01").json()["items"][0]
    assert overdue["display_state"] == "overdue" and overdue["days_overdue"] == 1


def test_unknown_deleted_and_foreign_invoices_are_absent(app: FastAPI, admin: Session) -> None:
    customer = make_customer(admin)["id"]
    kept = issued_invoice(admin, customer)["id"]
    removed = make_invoice_from_scratch(admin, customer)["id"]
    assert admin.delete(f"/invoices/{removed}").status_code == 204
    ids = [kept, kept, removed, "inconnu"]
    assert [i["id"] for i in summaries(admin, ids).json()["items"]] == [kept]
    assert summaries(Session(app, ADMIN_B), ids).json() == {"items": []}


def test_bounds(admin: Session) -> None:
    for ids in ([], [str(n) for n in range(51)], ["x" * 65]):
        assert_problem(summaries(admin, ids), 422, "invalid_query")
    assert summaries(admin, [str(n) for n in range(50)]).status_code == 200


def test_permissions_and_suspension(world: World, app: FastAPI) -> None:
    for path in ("/invoice-summaries?id=a", "/tax-groups"):
        assert Session(app, READER_A).get(path).status_code == 200
        assert_problem(Session(app, NOBODY_A).get(path), 403, "permission_denied")
    admin = Session(app, ADMIN_A)
    set_company(world.control, world.company_a, statut="suspendue")
    world.runtime.invalidate(world.company_a)
    for path in ("/invoice-summaries?id=a", "/tax-groups"):
        assert_problem(admin.get(path), 403, "company_suspended")


def test_tax_groups_are_listed(admin: Session) -> None:
    items = admin.get("/tax-groups").json()["items"]
    assert items and all(Decimal(i["vat_rate"]) >= 0 and i["code"] for i in items)


def test_no_configured_tax_group_gives_an_empty_list() -> None:
    api: Any = object.__new__(SalesApi)
    api._settings = SimpleNamespace(tax_groups=())
    api._invoice_queries = SimpleNamespace(ensure_can_view=lambda actor: None)
    assert api.tax_groups(None) == []


@pytest.mark.parametrize(
    ("status", "kind", "cancelled", "net", "days", "expected"),
    [
        (InvoiceStatus.DRAFT, "avoir", False, "5", 0, "draft"),
        (InvoiceStatus.REJECTED, "vente", False, "5", 0, "rejected"),
        (InvoiceStatus.CERTIFIED, "avoir", False, "0", 0, "credit_note"),
        (InvoiceStatus.VALIDATED, "vente", True, "0", 0, "cancelled"),
        (InvoiceStatus.CERTIFIED, "vente", False, "0", 3, "paid"),
        (InvoiceStatus.VALIDATED, "vente", False, "5", 3, "overdue"),
        (InvoiceStatus.VALIDATED, "vente", False, "5", 0, "issued"),
    ],
)
def test_display_state_priority(
    status: InvoiceStatus, kind: str, cancelled: bool, net: str, days: int, expected: str
) -> None:
    view: Any = SimpleNamespace(
        invoice=SimpleNamespace(status=status, invoice_type=kind),
        cancelled=cancelled,
        net_due=SimpleNamespace(amount=Decimal(net)),
        days_overdue=days,
    )
    assert display_state(view) == expected
