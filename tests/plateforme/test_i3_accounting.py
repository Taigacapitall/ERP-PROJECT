"""I3 : parcours API de la comptabilité (vraies sessions, gardes D2, module réel par entreprise)."""

from __future__ import annotations

import io
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from openpyxl import load_workbook
from sqlalchemy.orm import Session as Db

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, READER_A, World, build_app
from tests.plateforme.test_api_ventes import Session, key
from vorpal.modules.comptabilite.adapters.persistence.sql import create_schema_v1
from vorpal.plateforme.api.modules.comptabilite import router
from vorpal.plateforme.api.schemas import accounting as out
from vorpal.plateforme.control.models import Entreprise

box = aw.box
strategy = aw.strategy
world = aw.world

A = "/accounting"


@pytest.fixture
def app(world: World) -> FastAPI:
    with Db(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["comptabilite"]
        db.commit()
    for company_id in (world.company_a, world.company_b):
        world.runtime.invalidate(company_id)
        with world.runtime.acquire(company_id) as tenant:
            create_schema_v1(tenant.engine)
            tenant.module("comptabilite").chart.install_defaults()  # type: ignore[attr-defined]
    return build_app(world, router)


def year(world: World) -> int:
    return world.clock().year


def draft(world: World, debit: str = "100.00", credit: str = "100.00", **extra: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "journal_code": "OD",
        "entry_date": f"{year(world)}-03-10",
        "currency": "USD",
        "label": "Apport",
        "lines": [{"account_code": "571", "debit": debit}, {"account_code": "101", "credit": credit}],
        **extra,
    }


def accounts_of(api: Session) -> list[str]:
    page = api.get(f"{A}/accounts?limit=100&filter[code][startswith]=57").json()
    return [a["code"] for a in page["items"]]


def body_for(api: Session, world: World, **extra: Any) -> dict[str, Any]:
    cash = accounts_of(api)[0]
    capital = api.get(f"{A}/accounts?filter[code][startswith]=10").json()["items"][0]["code"]
    body = draft(world, **extra)
    body["lines"][0]["account_code"] = cash
    body["lines"][1]["account_code"] = capital
    return body


def span(world: World) -> str:
    return f"date_from={year(world)}-01-01&date_to={year(world)}-12-31"


def test_entry_report_reverse_export(app: FastAPI, world: World) -> None:
    api = Session(app, ADMIN_A)
    body = body_for(api, world)
    same = key()
    first = api.post(f"{A}/entries", body, headers=same)
    assert first.status_code == 201, first.text
    out.EntryOut.model_validate(first.json())
    assert api.post(f"{A}/entries", body, headers=same).json() == first.json()
    assert api.post(f"{A}/entries", body, headers=key()).json()["id"] == first.json()["id"]
    listed = api.get(f"{A}/entries").json()
    out.EntryPage.model_validate(listed)
    assert len(listed["items"]) == 1

    balance = api.get(f"{A}/reports/trial-balance?{span(world)}").json()
    out.TrialBalanceOut.model_validate(balance)
    assert balance["balanced"] is True
    assert balance["totals"]["period_debit"] == balance["totals"]["period_credit"] == "100.00"
    sheet = api.get(f"{A}/reports/balance-sheet?as_of={year(world)}-12-31").json()
    out.StatementOut.model_validate(sheet)
    assert sheet["balanced"] is True
    ledger = api.get(f"{A}/reports/general-ledger?{span(world)}")
    out.GeneralLedgerOut.model_validate(ledger.json())
    out.StatementOut.model_validate(api.get(f"{A}/reports/income-statement?{span(world)}").json())

    for name, query in (
        ("trial-balance", span(world)),
        ("general-ledger", span(world)),
        ("balance-sheet", f"as_of={year(world)}-12-31"),
        ("income-statement", span(world)),
        ("journal", span(world)),
    ):
        response = api.get(f"{A}/exports/{name}.xlsx?{query}")
        assert response.status_code == 200, (name, response.text)
        cells = [str(c.value) for row in load_workbook(io.BytesIO(response.content)).active for c in row]
        assert any("A_VALIDER" in c for c in cells), name

    entry_id = first.json()["id"]
    reason = {"reason": "Erreur de saisie", "on_date": f"{year(world)}-03-11"}
    reversal = api.post(f"{A}/entries/{entry_id}/reverse", reason, headers=key())
    assert reversal.status_code == 201, reversal.text
    assert reversal.json()["reversal_of"] == entry_id
    assert api.get(f"{A}/entries/{entry_id}").json()["reversed_by"] == reversal.json()["id"]
    assert api.client.patch(f"/api/v1{A}/entries/{entry_id}").status_code in (403, 405)


def test_pagination_cursor(app: FastAPI, world: World) -> None:
    api = Session(app, ADMIN_A)
    for _ in range(3):
        assert api.post(f"{A}/entries", body_for(api, world), headers=key()).status_code == 201
    first = api.get(f"{A}/entries?limit=2").json()
    second = api.get(f"{A}/entries?limit=2&cursor={first['next_cursor']}").json()
    ids = [e["id"] for e in first["items"] + second["items"]]
    assert len(set(ids)) == 3 and second["has_more"] is False


def test_rejections(app: FastAPI, world: World) -> None:
    api = Session(app, ADMIN_A)
    unbalanced = body_for(api, world, credit="90.00")
    assert api.post(f"{A}/entries", unbalanced, headers=key()).status_code == 422
    assert api.post(f"{A}/entries", body_for(api, world)).status_code in (400, 422, 428)
    cdf = body_for(api, world, currency="CDF")
    assert api.post(f"{A}/entries", cdf, headers=key()).status_code == 422
    assert api.get(f"{A}/entries").json()["items"] == []


def test_lock_and_close(app: FastAPI, world: World) -> None:
    api = Session(app, ADMIN_A)
    assert api.post(f"{A}/entries", body_for(api, world), headers=key()).status_code == 201
    y = str(year(world))
    assert_problem(
        api.post(f"{A}/fiscal-years/{y}/close", {"confirm": "non"}, headers=key()),
        422,
        "confirmation_mismatch",
    )
    closed = api.post(f"{A}/fiscal-years/{y}/close", {"confirm": y}, headers=key())
    assert closed.status_code == 200, closed.text
    out.CloseOut.model_validate(closed.json())
    periods = api.get(f"{A}/periods").json()
    out.PeriodsOut.model_validate(periods)
    assert periods["fiscal_years"][0]["status"] == "CLOSED"
    assert api.post(f"{A}/entries", body_for(api, world), headers=key()).status_code == 422
    with world.runtime.acquire(world.company_a) as tenant:
        actions = {r.action for r in tenant.audit.entries}  # type: ignore[attr-defined]
    assert "accounting.year.closed" in actions


def test_admin_creation_contracts(app: FastAPI) -> None:
    api = Session(app, ADMIN_A)
    account = api.post(f"{A}/accounts", {"code": "57199", "name": "Caisse annexe"})
    assert account.status_code == 201, account.text
    out.AccountOut.model_validate(account.json())
    journal = api.post(f"{A}/journals", {"code": "CX2", "name": "Caisse 2", "kind": "CASH"})
    assert journal.status_code == 201, journal.text
    out.JournalList.model_validate(api.get(f"{A}/journals").json())


def test_rights_isolation_and_inactive(app: FastAPI, world: World) -> None:
    admin, reader, nobody, other = (Session(app, u) for u in (ADMIN_A, READER_A, NOBODY_A, ADMIN_B))
    body = body_for(admin, world)
    entry_id = admin.post(f"{A}/entries", body, headers=key()).json()["id"]
    assert reader.get(f"{A}/entries").status_code == 200
    assert reader.post(f"{A}/entries", body, headers=key()).status_code == 403
    assert reader.post(f"{A}/fiscal-years", {"year": 2030}).status_code == 403
    assert nobody.get(f"{A}/entries").status_code == 403
    assert other.get(f"{A}/entries").json()["items"] == []
    assert other.get(f"{A}/entries/{entry_id}").status_code == 404
    reverse = other.post(f"{A}/entries/{entry_id}/reverse", {"reason": "x"}, headers=key())
    assert reverse.status_code == 404, reverse.text
    with Db(world.control) as db:
        company = db.get(Entreprise, world.company_a)
        assert company is not None
        company.modules_actifs = []
        db.commit()
    world.runtime.invalidate(world.company_a)
    assert_problem(admin.get(f"{A}/entries"), 404, "module_unavailable")
