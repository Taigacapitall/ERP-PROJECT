"""Session 2 : Trésorerie. Tout l'argent est tracé, les soldes se recalculent depuis les mouvements."""

from __future__ import annotations

import base64
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session as Db

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, READER_A, World, build_app
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.test_api_ventes import Session, key
from tests.plateforme.test_i1_purchases import invoice, make_order, post, receipt
from vorpal.plateforme.api.modules.achats import router as achats_router
from vorpal.plateforme.api.modules.tresorerie import router as treasury_router
from vorpal.plateforme.api.modules.ventes import router as sales_router
from vorpal.plateforme.api.schemas import treasury as out
from vorpal.plateforme.control.models import Appartenance, Entreprise, Role
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security.passwords import PasswordService

box = aw.box
strategy = aw.strategy
world = aw.world
T = "/treasury"
SECOND = "second_a@exemple.cd"
PDF = {"filename": "recu.pdf", "content_base64": base64.b64encode(b"%PDF-1.4 recu").decode()}


@pytest.fixture
def app(world: World) -> FastAPI:
    with Db(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["ventes", "achats", "tresorerie"]
        # Une seconde personne de l'entreprise A qui peut approuver.
        admin = db.query(Role).filter_by(code="administrateur", entreprise_id=None).one()
        user = create_user(db, email=SECOND, nom="second", password=GOOD_PASSWORD, hasher=PasswordService())
        db.add(Appartenance(utilisateur_id=user.id, entreprise_id=world.company_a, role_id=admin.id))
        db.commit()
    for company_id in (world.company_a, world.company_b):
        world.runtime.invalidate(company_id)
    return build_app(world, sales_router, achats_router, treasury_router)


def account(api: Session, name: str, kind: str = "cash", currency: str = "USD") -> str:
    ident = str(uuid.uuid4())
    response = api.post(f"{T}/accounts", {"id": ident, "name": name, "kind": kind, "currency": currency})
    assert response.status_code == 201, response.text
    return ident


def body(account_id: str, amount: str, kind: str = "out", **extra: Any) -> dict[str, Any]:
    category = {"out": "loyer", "in": "apport", "transfer": "transfert"}[kind]
    return {
        "id": str(uuid.uuid4()), "type": kind, "account_id": account_id, "amount": amount,
        "movement_date": "2026-11-29", "reason": "Motif d'essai", "category": category,
        "counterparty": "M. Kabila", **extra,
    }


def move(api: Session, account_id: str, amount: str, kind: str = "out", **extra: Any) -> Any:
    return api.post(f"{T}/movements", body(account_id, amount, kind, **extra), key())


def balances(api: Session) -> dict[str, str]:
    items = api.get(f"{T}/accounts").json()["items"]
    return {item["name"]: item["balance"] for item in items}


def thresholds(api: Session, **values: str | None) -> None:
    current = api.get(f"{T}/settings").json()
    response = api.client.put(
        f"/api/v1{T}/settings", json={**current, **values}, headers={"X-CSRF-Token": api.csrf}
    )
    assert response.status_code == 200, response.text


def test_balances_come_from_movements_and_nothing_can_be_changed(app: FastAPI, world: World) -> None:
    admin = Session(app, ADMIN_A)
    cash, bank = account(admin, "Caisse USD"), account(admin, "Banque", "bank")
    first = body(cash, "100.00", "in")
    headers = key()
    assert admin.post(f"{T}/movements", first, headers).status_code == 201
    assert admin.post(f"{T}/movements", first, headers).status_code == 201  # rejeu : pas de doublon
    spent = move(admin, cash, "30.25")
    assert spent.status_code == 201, spent.text
    out.TreasuryMovementList.model_validate(spent.json())
    assert move(admin, cash, "20.00", "transfer", to_account_id=bank).status_code == 201
    assert balances(admin) == {"Banque": "20.00", "Caisse USD": "49.75"}

    assert_problem(move(admin, cash, "0"), 422, "treasury_amount")
    assert_problem(move(admin, cash, "5", reason=" "), 422, "validation_error")
    assert_problem(move(admin, cash, "5", counterparty=" "), 422, "validation_error")

    line = spent.json()["items"][0]["id"]
    with world.runtime.acquire(world.company_a) as tenant:
        for statement in ("UPDATE treasury_movements SET amount_minor = 1", "DELETE FROM treasury_movements"):
            with pytest.raises(Exception, match="immuable"), tenant.engine.begin() as connection:
                connection.execute(text(statement))
    undone = admin.post(f"{T}/movements/{line}/reverse", {"reason": "Erreur de saisie"}, key())
    assert undone.status_code == 201, undone.text
    assert balances(admin)["Caisse USD"] == "80.00"
    again = admin.post(f"{T}/movements/{line}/reverse", {"reason": "Encore"}, key())
    assert_problem(again, 409, "treasury_already_reversed")


def test_currencies_never_mix_and_exchange_takes_both_amounts(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    usd, cdf = account(admin, "Caisse USD"), account(admin, "Caisse CDF", currency="CDF")
    assert_problem(move(admin, usd, "10", "transfer", to_account_id=cdf), 422, "treasury_both_amounts")
    done = move(admin, usd, "10", "transfer", to_account_id=cdf, to_amount="28000")
    assert done.status_code == 201, done.text
    assert balances(admin) == {"Caisse CDF": "28000.00", "Caisse USD": "-10.00"}


def test_thresholds_are_set_by_each_company(app: FastAPI) -> None:
    admin, second = Session(app, ADMIN_A), Session(app, SECOND)
    cash = account(admin, "Caisse USD")
    assert admin.get(f"{T}/settings").json() == {
        "approval_usd": None, "approval_cdf": None, "receipt_usd": None, "receipt_cdf": None,
    }
    assert move(admin, cash, "5000").json()["items"][0]["status"] == "VALIDATED"
    thresholds(admin, approval_usd="100", receipt_usd="50")
    assert Session(app, ADMIN_B).get(f"{T}/settings").json()["approval_usd"] is None

    assert move(admin, cash, "50").status_code == 201  # « au-dessus » : le seuil lui-même passe
    assert_problem(move(admin, cash, "50.01"), 422, "treasury_receipt_required")
    bad = {"filename": "x.pdf", "content_base64": base64.b64encode(b"pas un pdf").decode()}
    assert_problem(move(admin, cash, "60", attachment=bad), 422, "treasury_receipt_type")
    big = move(admin, cash, "200", attachment=PDF).json()["items"][0]
    assert big["status"] == "PENDING" and big["has_attachment"]
    assert balances(admin)["Caisse USD"] == "-5050.00"  # en attente : le solde ne bouge pas
    assert_problem(
        admin.post(f"{T}/movements/{big['id']}/approve", {}, key()), 409, "treasury_second_person"
    )
    ok = second.post(f"{T}/movements/{big['id']}/approve", {}, key())
    assert ok.status_code == 200, ok.text
    assert ok.json()["items"][0]["approved_by"] == SECOND
    assert balances(admin)["Caisse USD"] == "-5250.00"
    file = admin.get(f"{T}/movements/{big['id']}/attachment")
    assert file.content == b"%PDF-1.4 recu"

    other = move(admin, cash, "300", attachment=PDF).json()["items"][0]
    assert second.post(f"{T}/movements/{other['id']}/reject", {"reason": "Non"}, key()).status_code == 200
    assert balances(admin)["Caisse USD"] == "-5250.00"


def paid_invoice(app: FastAPI, admin: Session, method: str, reference: str) -> str:
    """Un client paie 12 USD dans Ventes ; rend l'identifiant du paiement."""
    customer = str(uuid.uuid4())
    made = admin.post("/customers", {"id": customer, "name": "Client " + reference}, key())
    assert made.status_code == 201, made.text
    payment = str(uuid.uuid4())
    paid = admin.post("/payments", {
        "id": payment, "customer_id": customer, "amount": "12.00", "currency": "USD",
        "method": method, "reference": reference, "allocations": [],
    }, key())
    assert paid.status_code == 201, paid.text
    return payment


def test_sales_receipts_arrive_once_and_are_taken_back(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    paid_invoice(app, admin, "CASH", "AVANT")  # encaissé avant tout compte : reprise
    waiting = admin.get(f"{T}/unassigned").json()
    out.TreasuryUnassignedList.model_validate(waiting)
    assert len(waiting["items"]) == 1
    account(admin, "Caisse USD")
    assert balances(admin) == {"Caisse USD": "12.00"}
    assert balances(admin) == {"Caisse USD": "12.00"}  # aucun doublon
    live = paid_invoice(app, admin, "CASH", "APRES")
    rows = admin.get(f"{T}/movements").json()["items"]
    assert {r["created_by"] for r in rows if r["source_id"] == live} == {ADMIN_A}
    cancelled = admin.post(f"/payments/{live}/cancel", {}, {**key(), "If-Match": '"v1"'})
    assert cancelled.status_code == 200, cancelled.text
    assert balances(admin) == {"Caisse USD": "12.00"}
    assert len(admin.get(f"{T}/movements").json()["items"]) == 3

    # Deux comptes mobile money possibles : on ne devine pas, on demande.
    mpesa, airtel = account(admin, "M-Pesa", "mpesa"), account(admin, "Airtel", "airtel")
    mobile = paid_invoice(app, admin, "MOBILE_MONEY", "MM1")
    waiting = admin.get(f"{T}/unassigned").json()["items"]
    assert [w["payment_id"] for w in waiting] == [mobile] and airtel
    done = admin.post(f"{T}/unassigned/{mobile}/assign", {"account_id": mpesa}, key())
    assert done.status_code == 201, done.text
    assert balances(admin)["M-Pesa"] == "12.00" and not admin.get(f"{T}/unassigned").json()["items"]


def supplier_invoice(admin: Session) -> dict[str, Any]:
    order = make_order(admin)  # 10 x 5 USD
    assert post(admin, f"/orders/{order['id']}/confirm").status_code == 200
    assert post(admin, f"/orders/{order['id']}/receipts", receipt(order, "10")).status_code == 201
    made = post(admin, "/invoices", invoice(order, "10"))
    assert made.status_code == 201, made.text
    return dict(made.json())


def pay(admin: Session, invoice_id: str, account_id: str, amount: str, **extra: Any) -> Any:
    return admin.post(f"{T}/supplier-payments", {
        "id": str(uuid.uuid4()), "invoice_id": invoice_id, "account_id": account_id,
        "amount": amount, "movement_date": "2026-11-29", "reason": "Règlement", **extra,
    }, key())


def test_supplier_invoices_are_paid_partly_in_either_currency(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    usd, cdf = account(admin, "Caisse USD"), account(admin, "Caisse CDF", currency="CDF")
    bill = supplier_invoice(admin)
    total = Decimal(bill["total_ttc"])
    assert pay(admin, bill["id"], usd, "20").status_code == 201
    assert_problem(pay(admin, bill["id"], cdf, "56000"), 422, "treasury_both_amounts")
    assert_problem(pay(admin, bill["id"], usd, str(total)), 409, "treasury_overpayment")
    francs = pay(admin, bill["id"], cdf, "56000", settled_amount="20")
    assert francs.status_code == 201, francs.text
    listed = admin.get(f"{T}/payables").json()
    out.TreasuryPayableList.model_validate(listed)
    open_one = listed["items"][0]
    assert Decimal(open_one["paid"]) == 40 and Decimal(open_one["remaining"]) == total - 40
    debt = admin.get("/purchases/debts").json()["items"][0]
    assert Decimal(debt["remaining"]) == total - 40
    assert_problem(
        admin.post(f"/purchases/invoices/{bill['id']}/cancel"), 409, "treasury_invoice_paid"
    )


def test_blind_closing_explains_the_difference(app: FastAPI, world: World) -> None:
    admin = Session(app, ADMIN_A)
    cash = account(admin, "Caisse USD")
    assert move(admin, cash, "100", "in").status_code == 201
    first = {"id": str(uuid.uuid4()), "account_id": cash, "counted": "90"}
    closed = admin.post(f"{T}/closings", first, key())
    assert closed.status_code == 201, closed.text
    assert closed.json()["expected"] == "100.00" and closed.json()["difference"] == "-10.00"
    assert closed.json()["status"] == "TO_EXPLAIN"
    again = {"id": str(uuid.uuid4()), "account_id": cash, "counted": "100"}
    assert_problem(admin.post(f"{T}/closings", again, key()), 409, "treasury_closing_exists")
    done = admin.post(f"{T}/closings/{first['id']}/explain", {"explanation": "Billet perdu"}, key())
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "CLOSED" and balances(admin) == {"Caisse USD": "90.00"}


def test_where_the_money_goes_and_excel(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    cash = account(admin, "Caisse USD")
    assert move(admin, cash, "10", category="salaire", counterparty="Jean").status_code == 201
    assert move(admin, cash, "4").status_code == 201
    query = "?date_from=2026-11-01&date_to=2026-11-30"
    report = admin.get(f"{T}/movements{query}&category=salaire").json()
    out.TreasuryMovementReport.model_validate(report)
    assert report["totals"] == [{"currency": "USD", "received": "0.00", "spent": "10.00"}]
    assert [g["label"] for g in report["by_person"]] == ["Jean"]
    sheet = admin.get(f"{T}/movements.xlsx{query}")
    assert sheet.status_code == 200 and sheet.content[:2] == b"PK"


def test_rights_and_isolation(app: FastAPI) -> None:
    admin, other = Session(app, ADMIN_A), Session(app, ADMIN_B)
    cash = account(admin, "Caisse USD")
    assert other.get(f"{T}/accounts").json()["items"] == []
    assert_problem(move(other, cash, "1"), 404, "not_found")
    assert_problem(Session(app, NOBODY_A).get(f"{T}/accounts"), 403, "permission_denied")
    reader = Session(app, READER_A)
    assert reader.get(f"{T}/accounts").json()["items"][0]["balance"] == "0.00"
    assert_problem(move(reader, cash, "1"), 403, "permission_denied")


def test_accounting_receives_every_movement_when_active(app: FastAPI, world: World) -> None:
    with Db(world.control) as db:
        company = db.get(Entreprise, world.company_a)
        assert company is not None
        company.modules_actifs = ["tresorerie", "comptabilite"]
        db.commit()
    world.runtime.invalidate(world.company_a)
    admin = Session(app, ADMIN_A)
    cash, bank = account(admin, "Caisse USD"), account(admin, "Banque", "bank")
    assert move(admin, cash, "50", "in").status_code == 201
    for category in ("salaire", "loyer", "transport", "communication", "frais_bancaires",
                     "impots_taxes", "carburant", "fournisseur"):
        assert move(admin, cash, "1", category=category).status_code == 201
    spent = move(admin, cash, "2").json()["items"][0]["id"]
    assert move(admin, cash, "3", "transfer", to_account_id=bank).status_code == 201
    assert admin.post(f"{T}/movements/{spent}/reverse", {"reason": "Erreur"}, key()).status_code == 201
    closing = {"id": str(uuid.uuid4()), "account_id": cash, "counted": "1"}
    assert admin.post(f"{T}/closings", closing, key()).status_code == 201
    assert admin.post(f"{T}/closings/{closing['id']}/explain", {"explanation": "x"}, key()).status_code == 200
    with world.runtime.acquire(world.company_a) as tenant, tenant.engine.connect() as connection:
        posted = connection.execute(text(
            "SELECT COUNT(*) FROM compta_entries WHERE source_ref LIKE 'tresorerie.%' "
            "OR source_ref LIKE 'reversal:%'"
        )).scalar()
    # 1 apport, 9 sorties, 2 jambes du transfert, 1 extourne, 1 écart.
    assert posted == 14


def test_cashier_counts_without_ever_seeing_a_balance(app: FastAPI, world: World) -> None:
    admin = Session(app, ADMIN_A)
    cash = account(admin, "Caisse USD")
    assert move(admin, cash, "100", "in").status_code == 201
    with Db(world.control) as db:
        role = db.query(Role).filter_by(code="vendeur", entreprise_id=None).one()
        link = db.query(Appartenance).join(Role, Role.id == Appartenance.role_id).filter(
            Appartenance.entreprise_id == world.company_a, Role.code == "lecteur"
        ).first()
        assert link is not None
        link.role_id = role.id
        db.commit()
    seller = Session(app, READER_A)
    listed = seller.get(f"{T}/accounts")
    assert listed.status_code == 200, listed.text
    out.TreasuryAccountList.model_validate(listed.json())
    assert listed.json()["items"][0]["balance"] is None
    assert_problem(seller.get(f"{T}/movements"), 403, "permission_denied")
    counted = seller.post(f"{T}/closings", {"id": str(uuid.uuid4()), "account_id": cash, "counted": "99"}, key())
    assert counted.status_code == 201, counted.text
    out.TreasuryClosingOut.model_validate(counted.json())
