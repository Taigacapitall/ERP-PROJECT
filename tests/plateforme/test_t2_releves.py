"""Session 3 : import des relevés (banque, mobile money) et rapprochement."""

from __future__ import annotations

import io
from typing import Any

from fastapi import FastAPI
from openpyxl import Workbook

from tests.plateforme import test_t1_tresorerie as t1
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, READER_A
from tests.plateforme.test_api_ventes import Session
from tests.plateforme.test_t1_tresorerie import account, move
from vorpal.plateforme.api.schemas import treasury as out

app, box, strategy, world = t1.app, t1.box, t1.strategy, t1.world
S = "/treasury/statements"
CSV = (
    "Date;Référence;Libellé;Débit;Crédit\n"
    "29/11/2026;MP-AAA111;Paiement loyer;30,25;\n"
    "29/11/2026;MP-BBB222;Dépôt client;;1 100,00\n"
    "30/11/2026;MP-CCC333;Frais de tenue;2,00;\n"
).encode()


def send(api: Session, path: str, data: bytes, name: str = "releve.csv", **params: Any) -> Any:
    return api.client.post(
        f"/api/v1{path}", params=params, files={"file": (name, data)}, headers={"X-CSRF-Token": api.csrf}
    )


def load(api: Session, account_id: str, data: bytes = CSV, name: str = "releve.csv", **extra: Any) -> Any:
    mapping = {"date": 0, "reference": 1, "description": 2, "debit": 3, "credit": 4, **extra}
    return send(api, S, data, name, account_id=account_id, **mapping)


def state(api: Session, account_id: str) -> dict[str, Any]:
    response = api.get(f"{S}/reconciliation?account_id={account_id}")
    assert response.status_code == 200, response.text
    out.StatementReconciliation.model_validate(response.json())
    return dict(response.json())


def test_columns_are_proposed_and_can_be_changed(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    found = send(admin, f"{S}/preview", CSV)
    assert found.status_code == 200, found.text
    out.StatementPreview.model_validate(found.json())
    assert found.json()["mapping"] == {
        "date": 0, "amount": None, "debit": 3, "credit": 4, "reference": 1, "description": 2, "currency": None,
    }
    titled = b"Relev\xc3\xa9 de compte;;\nDate;Montant;Ref\n29/11/2026;-5;A\n"
    assert send(admin, f"{S}/preview", titled, header_row=2).json()["headers"] == ["Date", "Montant", "Ref"]


def test_three_lists_and_no_duplicate(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    mpesa = account(admin, "M-Pesa USD", "mpesa")
    assert move(admin, mpesa, "30.25", reason="Loyer MP-AAA111").status_code == 201
    assert move(admin, mpesa, "1100", "in").status_code == 201
    assert move(admin, mpesa, "7.00", reason="Jamais passé").status_code == 201
    first = load(admin, mpesa)
    assert first.status_code == 201, first.text
    out.StatementImportOut.model_validate(first.json())
    assert (first.json()["added"], first.json()["already_known"], first.json()["rejected"]) == (3, 0, [])
    again = load(admin, mpesa)
    assert (again.json()["added"], again.json()["already_known"]) == (0, 3)

    result = state(admin, mpesa)
    assert sorted((p["line"]["reference"], p["by"]) for p in result["matched"]) == [
        ("MP-AAA111", "reference"), ("MP-BBB222", "date_amount"),
    ]
    assert [x["reference"] for x in result["missing_in_vorpal"]] == ["MP-CCC333"]
    assert [m["amount"] for m in result["missing_in_statement"]] == ["7.00"]
    assert len(result["batches"]) == 1

    # La saisie faite après l'import est reconnue sans réimporter.
    assert move(admin, mpesa, "2", movement_date="2026-11-30", reason="Frais").status_code == 201
    assert state(admin, mpesa)["missing_in_vorpal"] == []


def test_identical_twins_are_kept_and_a_batch_can_be_removed(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    cash = account(admin, "Banque", "bank")
    book = Workbook()
    for row in (["Date", "Montant"], ["2026-11-29", -5], ["2026-11-29", -5]):
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    done = send(admin, S, buffer.getvalue(), "r.xlsx", account_id=cash, date=0, amount=1)
    assert done.json()["added"] == 2, done.text
    assert send(admin, S, buffer.getvalue(), "r.xlsx", account_id=cash, date=0, amount=1).json()["added"] == 0
    assert move(admin, cash, "5").status_code == 201
    result = state(admin, cash)
    assert (len(result["matched"]), len(result["missing_in_vorpal"])) == (1, 1)
    removed = admin.client.delete(f"/api/v1{S}/{done.json()['batch_id']}", headers={"X-CSRF-Token": admin.csrf})
    assert removed.status_code == 204, removed.text
    assert state(admin, cash)["missing_in_vorpal"] == []


def test_bad_lines_are_reported_and_bad_requests_refused(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    mpesa = account(admin, "M-Pesa USD", "mpesa")
    data = (
        b"Date;Montant;Devise\n31/02/2026;5;USD\n29/11/2026;abc;USD\n29/11/2026;5;CDF\n"
        b"29/11/2026;1.234,50;USD\nTotal;;\n"
    )
    done = send(admin, S, data, account_id=mpesa, date=0, amount=1, currency=2)
    assert done.status_code == 201, done.text
    assert done.json()["added"] == 1
    assert [(r["line"], r["reason"]) for r in done.json()["rejected"]] == [
        (2, "date"), (3, "amount"), (4, "currency"), (6, "date"),
    ]
    assert state(admin, mpesa)["missing_in_vorpal"][0]["amount"] == "1234.50"
    assert_problem(send(admin, S, data, account_id=mpesa, date=0), 422, "statement_mapping")
    assert_problem(send(admin, S, data, account_id=mpesa, date=0, amount=9), 422, "statement_mapping")


def test_rights_and_companies_are_separate(app: FastAPI) -> None:
    admin, reader, other = Session(app, ADMIN_A), Session(app, READER_A), Session(app, ADMIN_B)
    mpesa = account(admin, "M-Pesa USD", "mpesa")
    assert load(reader, mpesa).status_code == 403
    assert load(other, mpesa).status_code == 404
