"""D5 / API Ventes de bout en bout : vraies sessions, vrais gardes D2, vrai module Ventes par entreprise.

Couvre : flux metier complet (client -> devis -> commande -> facture -> emission -> paiement), PDF et CSV
REELS, ETag / If-Match (la ou ils existent), Idempotency-Key, pagination D3, permissions, module inactif,
isolation entre entreprises sur chaque route, cartographie des erreurs HTTP.
"""

from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    READER_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.d3_world import activate_sales
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.api.guards import RouteInfo, tenant_routes
from vorpal.plateforme.api.modules.ventes import router as ventes_router

box = aw.box
strategy = aw.strategy
world = aw.world

BASE = "/api/v1"
FORMULA_NAME = '=HYPERLINK("http://evil.example","clic")'


class Session:
    """Un navigateur connecte (cookie + jeton CSRF)."""

    def __init__(self, app: FastAPI, email: str) -> None:
        self.client: TestClient = new_client(app)
        self.csrf = login_ok(self.client, email)

    def _h(self, headers: dict[str, str] | None) -> dict[str, str]:
        return {**csrf_headers(self.csrf), **(headers or {})}

    def get(self, path: str, **kw: Any) -> Any:
        return self.client.get(BASE + path, **kw)

    def post(self, path: str, json: Any = None, headers: dict[str, str] | None = None) -> Any:
        return self.client.post(BASE + path, json=json if json is not None else {}, headers=self._h(headers))

    def put(self, path: str, json: Any, headers: dict[str, str] | None = None) -> Any:
        return self.client.put(BASE + path, json=json, headers=self._h(headers))

    def patch(self, path: str, json: Any, headers: dict[str, str] | None = None) -> Any:
        return self.client.patch(BASE + path, json=json, headers=self._h(headers))

    def delete(self, path: str, headers: dict[str, str] | None = None) -> Any:
        return self.client.delete(BASE + path, headers=self._h(headers))


def key() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    return build_app(world, ventes_router)


@pytest.fixture
def admin(app: FastAPI) -> Session:
    return Session(app, ADMIN_A)


@pytest.fixture
def beta(app: FastAPI) -> Session:
    return Session(app, ADMIN_B)


@pytest.fixture
def reader(app: FastAPI) -> Session:
    return Session(app, READER_A)


# ------------------------------------------------------------------ fabriques
def make_customer(s: Session, name: str = "Alpha") -> dict[str, Any]:
    r = s.post("/customers", {"name": name})
    assert r.status_code == 201, r.text
    result: dict[str, Any] = r.json()
    # Contrat D3 : un client est serialise `{"partner": {"id", "name", ...}, ...}` (pas d'`id` a la racine).
    # Les autres tests de ce fichier lisent `customer["id"]` : on l'expose ici, cote test uniquement.
    result["id"] = result["partner"]["id"]
    return result


def quote_body(customer_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "customer_id": customer_id,
        "valid_until": "2027-01-31",
        "lines": [{"designation": "Prestation", "quantity": "2", "unit_price_ht": "50.00", "tax_group": "A"}],
        **extra,
    }


def make_quote(s: Session, customer_id: str) -> dict[str, Any]:
    r = s.post("/quotes", quote_body(customer_id))
    assert r.status_code == 201, r.text
    result: dict[str, Any] = r.json()
    return result


def make_invoice_from_scratch(s: Session, customer_id: str, price: str = "100.00") -> dict[str, Any]:
    body = {
        "customer_id": customer_id,
        "due_date": "2027-02-28",
        "lines": [{"designation": "Prestation", "quantity": "1", "unit_price_ht": price, "tax_group": "A"}],
    }
    r = s.post("/invoices", body)
    assert r.status_code == 201, r.text
    result: dict[str, Any] = r.json()
    return result


def issued_invoice(s: Session, customer_id: str, price: str = "100.00") -> dict[str, Any]:
    draft = make_invoice_from_scratch(s, customer_id, price)
    r = s.post(f"/invoices/{draft['id']}/issue")
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


# ====================================================================== flux metier complet
def test_full_sales_flow_from_customer_to_payment(admin: Session) -> None:
    customer = make_customer(admin, "Alpha")
    quote = make_quote(admin, customer["id"])
    assert quote["status"] == "DRAFT" and quote["number"]
    for action, expected in (("send", "SENT"), ("accept", "ACCEPTED")):
        r = admin.post(f"/quotes/{quote['id']}/{action}")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == expected

    ordered = admin.post(f"/quotes/{quote['id']}/order", {}, key())
    assert ordered.status_code == 201, ordered.text
    order = ordered.json()
    assert ordered.headers["Location"] == f"{BASE}/orders/{order['id']}"
    assert admin.post(f"/orders/{order['id']}/confirm").json()["status"] == "CONFIRMED"

    invoiced = admin.post(f"/orders/{order['id']}/invoice", {}, key())
    assert invoiced.status_code == 201, invoiced.text
    draft = invoiced.json()
    assert invoiced.headers["ETag"].startswith('"v')
    issued = admin.post(f"/invoices/{draft['id']}/issue")
    assert issued.status_code == 200, issued.text
    assert issued.json()["number"]

    view = admin.get(f"/invoices/{draft['id']}").json()
    assert Decimal(view["net_due"]["amount"]) == Decimal("116.00")  # 2 x 50 HT + TVA 16 %

    unpaid = admin.get("/unpaid-invoices").json()
    assert [i["id"] for i in unpaid["items"]] == [draft["id"]]

    paid = admin.post(
        "/payments",
        {
            "customer_id": customer["id"],
            "amount": "116.00",
            "currency": "USD",
            "method": "CASH",
            "allocations": [{"invoice_id": draft["id"], "amount": "116.00"}],
        },
        key(),
    )
    assert paid.status_code == 201, paid.text
    assert Decimal(admin.get(f"/invoices/{draft['id']}").json()["net_due"]["amount"]) == Decimal("0")
    assert admin.get("/unpaid-invoices").json()["items"] == []

    payment = paid.json()
    assert admin.post(f"/payments/{payment['id']}/cancel").status_code == 428  # If-Match obligatoire
    cancelled = admin.post(f"/payments/{payment['id']}/cancel", None, {"If-Match": paid.headers["ETag"]})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"
    assert [i["id"] for i in admin.get("/unpaid-invoices").json()["items"]] == [draft["id"]]


def test_customer_statement_uses_currency_codes_as_keys(admin: Session) -> None:
    customer = make_customer(admin)
    issued_invoice(admin, customer["id"])
    statement = admin.get(f"/customers/{customer['id']}/statement")
    assert statement.status_code == 200, statement.text
    assert "USD" in statement.json()["totals"]


# ====================================================================== PDF et CSV reels
def test_invoice_pdf_is_a_real_pdf(admin: Session) -> None:
    pytest.importorskip("reportlab")
    customer = make_customer(admin)
    invoice = issued_invoice(admin, customer["id"])
    r = admin.get(f"/invoices/{invoice['id']}/pdf")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-") and b"%%EOF" in r.content[-64:]
    assert invoice["number"] in r.headers["content-disposition"]
    assert len(r.content) > 1000


def test_quote_pdf_is_a_real_pdf(admin: Session) -> None:
    pytest.importorskip("reportlab")
    quote = make_quote(admin, make_customer(admin)["id"])
    r = admin.get(f"/quotes/{quote['id']}/pdf")
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF-")


def test_pdf_answers_503_when_the_rendering_library_is_missing(
    admin: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import vorpal.modules.ventes.api_facade as facade

    invoice = issued_invoice(admin, make_customer(admin)["id"])
    quote = make_quote(admin, make_customer(admin, "Autre")["id"])
    monkeypatch.setattr(facade, "find_spec", lambda _name: None)
    assert_problem(admin.get(f"/invoices/{invoice['id']}/pdf"), 503, "pdf_unavailable")
    assert_problem(admin.get(f"/quotes/{quote['id']}/pdf"), 503, "pdf_unavailable")


def test_a_draft_invoice_cannot_be_printed(admin: Session) -> None:
    pytest.importorskip("reportlab")
    draft = make_invoice_from_scratch(admin, make_customer(admin)["id"])
    assert_problem(admin.get(f"/invoices/{draft['id']}/pdf"), 409, "sales_conflict_error")


def test_csv_export_neutralises_formula_cells(admin: Session) -> None:
    safe = make_customer(admin, "Dupont")
    evil = make_customer(admin, FORMULA_NAME)
    issued_invoice(admin, safe["id"])
    issued_invoice(admin, evil["id"], "50.00")
    r = admin.get("/invoices/export.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "factures.csv" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text), delimiter=";"))
    assert rows[0][:4] == ["numero", "type", "statut", "client"]
    clients = {row[3] for row in rows[1:]}
    assert "Dupont" in clients
    assert "'" + FORMULA_NAME in clients
    for row in rows[1:]:
        for cell in [*row[:4], row[6]]:  # cellules texte : jamais de formule en tete
            assert not cell.startswith(("=", "+", "-", "@"))


def test_csv_export_filters_and_rejects_bad_filters(admin: Session) -> None:
    customer = make_customer(admin)
    issued_invoice(admin, customer["id"])
    other = make_customer(admin, "Autre")
    only = admin.get("/invoices/export.csv", params={"customer_id": other["id"]})
    assert only.status_code == 200
    assert len(list(csv.reader(io.StringIO(only.text), delimiter=";"))) == 1  # en-tete seul
    assert_problem(admin.get("/invoices/export.csv", params={"status": "N_IMPORTE_QUOI"}), 422, "sales_validation_error")
    assert admin.get("/invoices/export.csv", params={"date_from": "pas-une-date"}).status_code == 422


# ====================================================================== ETag / If-Match
def test_customer_update_requires_a_matching_if_match(admin: Session) -> None:
    customer = make_customer(admin)
    created = admin.get(f"/customers/{customer['id']}")
    etag = created.headers["ETag"]
    assert_problem(admin.patch(f"/customers/{customer['id']}", {"name": "Nouveau"}), 428, "precondition_required")
    ok = admin.patch(f"/customers/{customer['id']}", {"name": "Nouveau"}, {"If-Match": etag})
    assert ok.status_code == 200, ok.text
    assert ok.json()["partner"]["name"] == "Nouveau" and ok.headers["ETag"] != etag
    stale = admin.patch(f"/customers/{customer['id']}", {"name": "Perime"}, {"If-Match": etag})
    assert_problem(stale, 412, "version_conflict")
    assert stale.headers["ETag"] == ok.headers["ETag"]


def test_if_match_is_refused_where_services_have_no_version_guard(admin: Session) -> None:
    customer = make_customer(admin)
    quote = make_quote(admin, customer["id"])
    r = admin.post(f"/quotes/{quote['id']}/send", None, {"If-Match": '"v1"'})
    assert_problem(r, 400, "if_match_unsupported")
    invoice = make_invoice_from_scratch(admin, customer["id"])
    r = admin.post(f"/invoices/{invoice['id']}/issue", None, {"If-Match": '"v1"'})
    assert_problem(r, 400, "if_match_unsupported")
    # et rien n'a ete modifie par ces requetes refusees
    assert admin.get(f"/quotes/{quote['id']}").json()["status"] == "DRAFT"


def test_draft_deletion_is_guarded_by_version_when_if_match_is_given(admin: Session) -> None:
    draft = make_invoice_from_scratch(admin, make_customer(admin)["id"])
    assert_problem(admin.delete(f"/invoices/{draft['id']}", {"If-Match": '"v9"'}), 412, "version_conflict")
    assert admin.delete(f"/invoices/{draft['id']}").status_code == 204
    assert_problem(admin.get(f"/invoices/{draft['id']}"), 404, "sales_not_found_error")


# ====================================================================== idempotence
def test_idempotency_key_replays_the_same_response(admin: Session) -> None:
    headers = key()
    first = admin.post("/customers", {"name": "Idem"}, headers)
    second = admin.post("/customers", {"name": "Idem"}, headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["partner"]["id"] == second.json()["partner"]["id"]
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert len(admin.get("/customers", params={"filter[name]": "Idem"}).json()["items"]) == 1


def test_idempotency_key_reused_with_another_body_is_refused(admin: Session) -> None:
    headers = key()
    assert admin.post("/customers", {"name": "Un"}, headers).status_code == 201
    assert_problem(admin.post("/customers", {"name": "Deux"}, headers), 422, "idempotency_key_reuse")


def test_non_replayable_operations_require_an_idempotency_key(admin: Session) -> None:
    customer = make_customer(admin)
    invoice = issued_invoice(admin, customer["id"])
    payment = {"customer_id": customer["id"], "amount": "10.00", "currency": "USD", "method": "CASH"}
    assert_problem(admin.post("/payments", payment), 400, "idempotency_key_required")
    assert_problem(admin.post(f"/invoices/{invoice['id']}/credit-notes", {"reason": "erreur"}), 400, "idempotency_key_required")
    assert admin.post("/payments", payment, key()).status_code == 201
    credit = admin.post(f"/invoices/{invoice['id']}/credit-notes", {"reason": "erreur"}, key())
    assert credit.status_code == 201, credit.text
    assert credit.json()["invoice_type"] == "avoir"


def test_client_supplied_uuid_is_validated_and_unique(admin: Session) -> None:
    cid = str(uuid.uuid4())
    assert admin.post("/customers", {"id": cid, "name": "A"}).status_code == 201
    assert_problem(admin.post("/customers", {"id": cid, "name": "B"}), 409, "duplicate_id")
    assert_problem(admin.post("/customers", {"id": "pas-un-uuid", "name": "C"}), 422, "invalid_uuid")


# ====================================================================== pagination et filtres (D3)
def test_quotes_and_orders_are_paginated_with_cursor(admin: Session) -> None:
    customer = make_customer(admin)
    ids = {make_quote(admin, customer["id"])["id"] for _ in range(3)}
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(3):
        params: dict[str, Any] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = admin.get("/quotes", params=params).json()
        assert len(page["items"]) <= 2
        seen |= {i["id"] for i in page["items"]}
        assert all("etag" in i and "version" in i for i in page["items"])
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert seen == ids
    assert admin.get("/orders").json()["items"] == []


def test_list_filters_are_validated(admin: Session) -> None:
    assert admin.get("/quotes", params={"filter[status]": "SENT"}).status_code == 200
    assert admin.get("/quotes", params={"filter[inconnu]": "x"}).status_code == 422
    assert admin.get("/quotes", params={"cursor": "n-importe-quoi"}).status_code in (400, 422)
    assert admin.get("/unpaid-invoices", params={"filter[overdue]": "true"}).status_code == 200


# ====================================================================== validation et erreurs HTTP
def test_unknown_body_fields_are_refused_so_the_company_can_never_be_chosen(admin: Session) -> None:
    for extra in ({"entreprise_id": "autre"}, {"tenant_id": "autre"}, {"inconnu": 1}):
        r = admin.post("/customers", {"name": "X", **extra})
        assert_problem(r, 422, "validation_error")


def test_money_must_be_a_strict_decimal_string(admin: Session) -> None:
    customer = make_customer(admin)
    # " 5" n'est pas listee : les espaces de bordure sont retires par le corps (`str_strip_whitespace`).
    for bad in ("1e3", "-5", "NaN", "12,5", "5 x", "0x10"):
        body = quote_body(customer["id"])
        body["lines"][0]["unit_price_ht"] = bad
        assert_problem(admin.post("/quotes", body), 422, "sales_validation_error")
    body = quote_body(customer["id"])
    body["lines"][0]["quantity"] = 2  # nombre JSON : refuse par le schema (chaine attendue)
    assert admin.post("/quotes", body).status_code == 422


def test_unknown_resources_answer_404_and_business_conflicts_answer_409(admin: Session) -> None:
    ghost = str(uuid.uuid4())
    for path in (f"/customers/{ghost}", f"/quotes/{ghost}", f"/orders/{ghost}", f"/invoices/{ghost}", f"/payments/{ghost}"):
        assert admin.get(path).status_code == 404, path
    customer = make_customer(admin)
    quote = make_quote(admin, customer["id"])
    assert admin.post(f"/quotes/{quote['id']}/accept").status_code == 409  # un devis brouillon ne s'accepte pas
    assert admin.post(f"/orders/{ghost}/confirm").status_code == 404


def test_currency_and_method_are_checked(admin: Session) -> None:
    customer = make_customer(admin)
    base = {"customer_id": customer["id"], "amount": "5.00", "currency": "USD", "method": "CASH"}
    assert_problem(admin.post("/payments", {**base, "method": "TROC"}, key()), 422, "sales_validation_error")
    assert admin.post("/payments", {**base, "currency": "usd"}, key()).status_code == 422
    assert_problem(admin.post("/payments", {**base, "currency": "ZZZ"}, key()), 422, "sales_validation_error")


def test_duplicate_payment_reference_is_a_conflict(admin: Session) -> None:
    customer = make_customer(admin)
    body = {"customer_id": customer["id"], "amount": "5.00", "currency": "USD", "method": "CASH", "reference": "REF-1"}
    assert admin.post("/payments", body, key()).status_code == 201
    assert admin.post("/payments", body, key()).status_code == 409


# ====================================================================== permissions
def test_a_reader_can_read_but_not_write(reader: Session, admin: Session) -> None:
    customer = make_customer(admin)
    assert reader.get("/customers").status_code == 200
    assert reader.get(f"/customers/{customer['id']}").status_code == 200
    denied = assert_problem(reader.post("/customers", {"name": "X"}), 403, "permission_denied")
    assert denied["permission"] == "ventes.create"
    denied = assert_problem(reader.post(f"/invoices/{uuid.uuid4()}/cancel", {"reason": "r"}), 403, "permission_denied")
    assert denied["permission"] == "ventes.admin"


def test_every_ventes_route_is_guarded_by_its_own_permission(app: FastAPI) -> None:
    rows = ventes_rows(app)
    assert len(rows) >= 30
    for row in rows:
        assert len(row.permissions) == 1 and row.permissions[0].startswith("ventes."), row.label
    needed = {r.permissions[0] for r in rows}
    assert needed == {"ventes.view", "ventes.create", "ventes.confirm", "ventes.admin"}


def ventes_rows(app: FastAPI) -> list[RouteInfo]:
    # Le monde de test ajoute ses propres routes (notes, whoami) ; /changes (D7) est une route de la Plateforme,
    # couverte par test_d7_changes_api.py : ce ne sont pas des routes Ventes.
    foreign = (f"{BASE}/notes", f"{BASE}/whoami", f"{BASE}/changes")
    return [r for r in tenant_routes(app) if not r.path.startswith(foreign)]


def fill(row: RouteInfo) -> str:
    path = row.path
    for name in row.path_params:
        path = path.replace("{" + name + "}", "x")
    return path


def call(client: TestClient, row: RouteInfo, csrf: str | None = None) -> Any:
    headers = csrf_headers(csrf) if csrf else {}
    if row.method in ("GET", "DELETE"):
        return client.request(row.method, fill(row), headers=headers)
    return client.request(row.method, fill(row), json={}, headers=headers)


def test_matrix_anonymous_callers_are_refused_everywhere(app: FastAPI) -> None:
    anonymous = new_client(app)
    for row in ventes_rows(app):
        assert_problem(call(anonymous, row), 401, "session_required")


def test_matrix_a_role_without_permission_is_refused_everywhere(app: FastAPI) -> None:
    client = new_client(app)
    csrf = login_ok(client, NOBODY_A)
    for row in ventes_rows(app):
        body = assert_problem(call(client, row, csrf), 403, "permission_denied")
        assert body["permission"] == row.permissions[0], row.label


def test_matrix_a_view_only_role_is_refused_on_every_other_permission(app: FastAPI) -> None:
    client = new_client(app)
    csrf = login_ok(client, READER_A)
    for row in ventes_rows(app):
        if row.permissions[0] == "ventes.view":
            continue
        assert_problem(call(client, row, csrf), 403, "permission_denied")


def test_matrix_a_suspended_company_is_refused_everywhere(world: World, app: FastAPI) -> None:
    client = new_client(app)
    csrf = login_ok(client, ADMIN_B)
    set_company(world.control, world.company_b, statut="suspendue")
    world.runtime.invalidate(world.company_b)
    for row in ventes_rows(app):
        assert_problem(call(client, row, csrf), 403, "company_suspended")


# ====================================================================== module inactif
def test_every_route_answers_404_when_the_module_is_not_active(world: World) -> None:
    app = build_app(world, ventes_router)  # activate_sales volontairement NON appele
    client = new_client(app)
    csrf = login_ok(client, ADMIN_A)
    for row in ventes_rows(app):
        assert_problem(call(client, row, csrf), 404, "module_unavailable")


# ====================================================================== isolation entre entreprises
def test_acme_never_reaches_beta_resources(admin: Session, beta: Session) -> None:
    b_customer = make_customer(beta, "SECRET-BETA")
    b_quote = make_quote(beta, b_customer["id"])
    assert beta.post(f"/quotes/{b_quote['id']}/send").status_code == 200
    assert beta.post(f"/quotes/{b_quote['id']}/accept").status_code == 200
    b_order = beta.post(f"/quotes/{b_quote['id']}/order", {}, key()).json()
    b_invoice = issued_invoice(beta, b_customer["id"])
    b_pay = beta.post(
        "/payments",
        {"customer_id": b_customer["id"], "amount": "5.00", "currency": "USD", "method": "CASH"},
        key(),
    ).json()
    c, q, o, i, p = b_customer["id"], b_quote["id"], b_order["id"], b_invoice["id"], b_pay["id"]
    stale = {"If-Match": '"v1"'}
    line = {"designation": "x", "quantity": "1", "unit_price_ht": "1.00", "tax_group": "A"}
    attempts: list[tuple[str, str, Any, dict[str, str]]] = [
        ("GET", f"/customers/{c}", None, {}),
        ("GET", f"/customers/{c}/statement", None, {}),
        ("PATCH", f"/customers/{c}", {"name": "pirate"}, stale),
        ("POST", f"/customers/{c}/deactivate", {}, stale),
        ("POST", f"/customers/{c}/reactivate", {}, stale),
        ("GET", f"/quotes/{q}", None, {}),
        ("GET", f"/quotes/{q}/pdf", None, {}),
        ("POST", f"/quotes/{q}/send", {}, {}),
        ("POST", f"/quotes/{q}/accept", {}, {}),
        ("POST", f"/quotes/{q}/reject", {}, {}),
        ("POST", f"/quotes/{q}/order", {}, key()),
        ("GET", f"/orders/{o}", None, {}),
        ("PUT", f"/orders/{o}/lines", {"lines": [line]}, {}),
        ("PUT", f"/orders/{o}/deposit", {"percent": "10"}, {}),
        ("POST", f"/orders/{o}/confirm", {}, {}),
        ("POST", f"/orders/{o}/cancel", {}, {}),
        ("POST", f"/orders/{o}/invoice", {}, key()),
        ("GET", f"/invoices/{i}", None, {}),
        ("GET", f"/invoices/{i}/pdf", None, {}),
        ("DELETE", f"/invoices/{i}", None, {}),
        ("POST", f"/invoices/{i}/issue", {}, {}),
        ("POST", f"/invoices/{i}/cancel", {"reason": "pirate"}, {}),
        ("POST", f"/invoices/{i}/credit-notes", {"reason": "pirate"}, key()),
        ("GET", f"/payments/{p}", None, {}),
        ("POST", f"/payments/{p}/allocations", {"invoice_id": i, "amount": "1.00"}, stale),
        ("POST", f"/payments/{p}/cancel", {}, stale),
        # creer chez soi en visant le client ou la facture d'une autre entreprise
        ("POST", "/quotes", quote_body(c), {}),
        ("POST", "/orders", {"customer_id": c, "lines": [line]}, {}),
        ("POST", "/invoices", {"customer_id": c, "due_date": "2027-02-28", "lines": [line]}, {}),
        ("POST", "/payments", {"customer_id": c, "amount": "1.00", "currency": "USD", "method": "CASH"}, key()),
    ]
    for method, path, body, headers in attempts:
        kwargs: dict[str, Any] = {"headers": {**csrf_headers(admin.csrf), **headers}}
        if body is not None:
            kwargs["json"] = body
        r = admin.client.request(method, BASE + path, **kwargs)
        assert r.status_code in (403, 404), f"FUITE {method} {path} -> {r.status_code} {r.text}"
        assert "SECRET-BETA" not in r.text, f"FUITE {method} {path}"
        assert r.headers["content-type"].startswith("application/problem+json"), f"{method} {path}"
    # les listes d'acme ne montrent rien de beta, et beta est intacte
    for resource in ("customers", "quotes", "orders", "invoices", "payments", "unpaid-invoices"):
        page = admin.get(f"/{resource}").json()
        assert "SECRET-BETA" not in str(page) and page["items"] == [], resource
    assert beta.get(f"/customers/{c}").json()["partner"]["name"] == "SECRET-BETA"
    assert beta.get(f"/quotes/{q}").json()["status"] == "CONVERTED"  # accepte puis converti en commande par beta


def test_a_cursor_issued_to_one_company_is_refused_by_another(admin: Session, beta: Session) -> None:
    for s in (admin, beta):
        for n in range(3):
            make_customer(s, f"C{n}")
    cursor = admin.get("/customers", params={"limit": 1}).json()["next_cursor"]
    assert cursor
    assert beta.get("/customers", params={"limit": 1, "cursor": cursor}).status_code in (400, 422)
