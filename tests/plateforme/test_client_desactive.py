"""Session 1, correction 4 : un client désactivé ne reçoit plus de brouillon, mais peut payer."""

from __future__ import annotations

import uuid

from tests.plateforme.test_api_ventes import (
    Session,
    admin,
    app,
    box,
    issued_invoice,
    key,
    make_customer,
    make_quote,
    strategy,
    world,
)

__all__ = ["admin", "app", "box", "strategy", "world"]

LINE = {"designation": "Service", "quantity": "1", "unit_price_ht": "10.00"}


def deactivate(s: Session, customer_id: str) -> None:
    version = s.get(f"/customers/{customer_id}").headers["ETag"]
    done = s.post(f"/customers/{customer_id}/deactivate", {}, {"If-Match": version})
    assert done.status_code == 200, done.text


def test_no_new_draft_direct_replayed_or_from_an_order(admin: Session) -> None:
    customer = make_customer(admin)["id"]
    quote = make_quote(admin, customer)
    for action in ("send", "accept"):
        admin.post(f"/quotes/{quote['id']}/{action}")
    order = admin.post(f"/quotes/{quote['id']}/order", {}, key()).json()
    assert admin.post(f"/orders/{order['id']}/confirm").status_code == 200
    deactivate(admin, customer)
    # Saisie hors ligne préparée avant la désactivation, rejouée avec son identifiant et sa clé.
    queued = {"id": str(uuid.uuid4()), "customer_id": customer, "due_date": "2027-02-28", "lines": [LINE]}
    for response in (
        admin.post("/invoices", queued, key()),
        admin.post(f"/orders/{order['id']}/invoice", {}, key()),
    ):
        assert (response.status_code, response.json()["code"]) == (409, "customer_inactive"), response.text
    assert admin.get(f"/invoices/{queued['id']}").status_code == 404
    assert admin.get(f"/orders/{order['id']}").json()["status"] == "CONFIRMED"


def test_issued_invoices_can_still_be_paid(admin: Session) -> None:
    customer = make_customer(admin)["id"]
    invoice = issued_invoice(admin, customer)
    deactivate(admin, customer)
    paid = admin.post(
        "/payments",
        {"customer_id": customer, "amount": "116.00", "currency": "USD", "method": "CASH",
         "allocations": [{"invoice_id": invoice["id"], "amount": "116.00"}]},
        key(),
    )
    assert paid.status_code == 201, paid.text
