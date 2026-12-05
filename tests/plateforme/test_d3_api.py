"""D3 / API de bout en bout : pagination par curseur, filtres, idempotence, ETag + If-Match, UUID client,
isolation entre entreprises. Vraies sessions, vrais gardes D2, vrai module Ventes par entreprise (C3)."""

from __future__ import annotations

import threading
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    READER_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.d3_world import (
    SLOW_ENTERED,
    SLOW_GATE,
    activate_sales,
    d3_router,
)

box = aw.box
strategy = aw.strategy
world = aw.world

BASE = "/api/v1"


@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    SLOW_GATE.clear()
    SLOW_ENTERED.clear()
    return build_app(world, d3_router())


class Session:
    """Un navigateur connecte (cookie + jeton CSRF)."""

    def __init__(self, app: FastAPI, email: str) -> None:
        self.client: TestClient = new_client(app)
        self.csrf = login_ok(self.client, email)

    def get(self, path: str, **kw: Any) -> Any:
        return self.client.get(BASE + path, **kw)

    def post(self, path: str, json: Any = None, headers: dict[str, str] | None = None) -> Any:
        return self.client.post(BASE + path, json=json, headers={**csrf_headers(self.csrf), **(headers or {})})

    def put(self, path: str, json: Any, headers: dict[str, str] | None = None) -> Any:
        return self.client.put(BASE + path, json=json, headers={**csrf_headers(self.csrf), **(headers or {})})

    def delete(self, path: str, headers: dict[str, str] | None = None) -> Any:
        return self.client.delete(BASE + path, headers={**csrf_headers(self.csrf), **(headers or {})})


@pytest.fixture
def admin(app: FastAPI) -> Session:
    return Session(app, ADMIN_A)


def make_customers(s: Session, names: list[str]) -> list[str]:
    ids = []
    for name in names:
        response = s.post("/customers", {"name": name})
        assert response.status_code == 201, response.text
        ids.append(response.json()["partner"]["id"])
    return ids


def walk(s: Session, path: str = "/customers", **params: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    query = dict(params)
    while True:
        response = s.get(path, params=query)
        assert response.status_code == 200, response.text
        page = response.json()
        items.extend(page["items"])
        if not page["has_more"]:
            assert page["next_cursor"] is None
            return items
        query["cursor"] = page["next_cursor"]


# ============================================================ pagination
def test_default_limit_and_empty_list(admin: Session) -> None:
    empty = admin.get("/customers").json()
    assert empty == {"items": [], "next_cursor": None, "has_more": False}
    make_customers(admin, [f"c{i:02d}" for i in range(52)])
    page = admin.get("/customers").json()
    assert len(page["items"]) == 50 and page["has_more"] is True and page["next_cursor"]


def test_traversal_returns_every_item_once_with_version_and_etag(admin: Session) -> None:
    ids = make_customers(admin, ["dupont", "martin"] * 6 + ["abel"])
    items = walk(admin, limit="4")
    got = [item["partner"]["id"] for item in items]
    assert sorted(got) == sorted(ids) and len(got) == len(set(got))
    assert all(item["version"] == 1 and item["etag"] == '"v1"' for item in items)
    assert [i["partner"]["name"] for i in items] == sorted(i["partner"]["name"] for i in items)


@pytest.mark.parametrize("value", ["0", "-1", "201", "1000", "abc", "1.5", " 5", ""])
def test_invalid_limits_are_rejected(admin: Session, value: str) -> None:
    response = admin.get("/customers", params={"limit": value})
    assert response.status_code == 422 and response.json()["code"] == "invalid_limit"


def test_limit_200_is_accepted(admin: Session) -> None:
    assert admin.get("/customers", params={"limit": "200"}).status_code == 200


def test_unknown_and_repeated_parameters_are_rejected(admin: Session) -> None:
    assert admin.get("/customers", params={"page": "2"}).status_code == 422
    assert admin.get("/customers", params={"deleted_at": "x"}).status_code == 422
    assert admin.get("/customers?limit=5&limit=6").status_code == 422


def test_forged_or_malformed_cursors_are_rejected(admin: Session) -> None:
    make_customers(admin, ["a", "b", "c"])
    cursor = admin.get("/customers", params={"limit": "1"}).json()["next_cursor"]
    body, mac = cursor.split(".")
    forged = [
        body + "." + ("A" if mac[0] != "A" else "B") + mac[1:],  # signature alteree
        body[:-2] + ("AA" if not body.endswith("AA") else "BB") + "." + mac,  # corps altere
        "x." + mac,
        "garbage",
        "a.b.c",
        ".",
    ]
    for bad in forged:
        response = admin.get("/customers", params={"limit": "1", "cursor": bad})
        assert response.status_code == 400 and response.json()["code"] == "invalid_cursor", bad
    assert admin.get("/customers", params={"cursor": ""}).status_code == 422


def test_cursor_is_bound_to_filters_sort_and_resource(admin: Session) -> None:
    make_customers(admin, ["a1", "a2", "a3", "b1"])
    cursor = admin.get("/customers", params={"limit": "1"}).json()["next_cursor"]
    for params in ({"filter[name][startswith]": "a"}, {"sort": "-name"}):
        response = admin.get("/customers", params={**params, "limit": "1", "cursor": cursor})
        assert response.status_code == 400 and response.json()["code"] == "invalid_cursor"
    assert admin.get("/invoices", params={"limit": "1", "cursor": cursor}).status_code == 400
    assert admin.get("/customers", params={"limit": "1", "cursor": cursor}).status_code == 200


def test_cursor_from_one_company_is_refused_in_another(app: FastAPI) -> None:
    a, b = Session(app, ADMIN_A), Session(app, ADMIN_B)
    make_customers(a, ["a1", "a2", "a3"])
    make_customers(b, ["b1", "b2", "b3"])
    cursor_a = a.get("/customers", params={"limit": "1"}).json()["next_cursor"]
    response = b.get("/customers", params={"limit": "1", "cursor": cursor_a})
    assert response.status_code == 400 and response.json()["code"] == "invalid_cursor"


def test_cursor_signed_with_another_server_key_is_refused(world: World, app: FastAPI) -> None:
    a = Session(app, ADMIN_A)
    make_customers(a, ["a1", "a2"])
    cursor = a.get("/customers", params={"limit": "1"}).json()["next_cursor"]
    assert cursor
    object.__setattr__(world.services, "cursor_key", b"\x01" * 32)  # redemarrage avec une autre cle
    response = a.get("/customers", params={"limit": "1", "cursor": cursor})
    assert response.status_code == 400 and response.json()["code"] == "invalid_cursor"


def test_companies_never_see_each_others_rows(app: FastAPI) -> None:
    a, b = Session(app, ADMIN_A), Session(app, ADMIN_B)
    ids_a = make_customers(a, ["chez-a-1", "chez-a-2"])
    ids_b = make_customers(b, ["chez-b-1"])
    assert {i["partner"]["id"] for i in walk(a)} == set(ids_a)
    assert {i["partner"]["id"] for i in walk(b)} == set(ids_b)
    assert b.get(f"/customers/{ids_a[0]}").status_code == 404  # lecture directe d'une ressource de l'autre
    assert walk(b, **{"filter[id]": ids_a[0]}) == []  # filtre ciblant une ligne de l'autre


def test_reader_can_list_but_unauthenticated_cannot(app: FastAPI) -> None:
    assert new_client(app).get(BASE + "/customers").status_code == 401
    assert Session(app, READER_A).get("/customers").status_code == 200


# ============================================================ filtres
def test_filters_and_sort_over_http(admin: Session) -> None:
    make_customers(admin, ["Societe Kasai", "Kasai Negoce", "Mwamba"])

    def names(**params: str) -> list[str]:
        return [i["partner"]["name"] for i in walk(admin, **params)]

    assert names(**{"filter[name][contains]": "kasai"}) == ["Kasai Negoce", "Societe Kasai"]
    assert names(**{"filter[name][contains]": "kasai", "sort": "-name"}) == ["Societe Kasai", "Kasai Negoce"]
    assert names(**{"filter[name]": "Mwamba"}) == ["Mwamba"]
    assert names(**{"filter[is_active]": "true", "filter[name][startswith]": "k"}) == ["Kasai Negoce"]
    assert names(**{"filter[is_active]": "false"}) == []
    assert names(**{"filter[name][in]": "Mwamba,Kasai Negoce"}) == ["Kasai Negoce", "Mwamba"]


@pytest.mark.parametrize(
    "params",
    [
        {"filter[total_ttc]": "1"},  # champ interdit
        {"filter[deleted_at]": "x"},
        {"filter[name][regex]": "x"},  # operateur inconnu
        {"filter[name][gt]": "x"},  # operateur non autorise pour ce champ
        {"filter[is_active]": "yes"},  # booleen mal forme
        {"filter[preferred_currency]": "XYZ"},  # hors enumeration
        {"filter[updated_at][gt]": "demain"},  # date mal formee
        {"filter[updated_at][gt]": "2026-12-01T10:00:00"},  # date-heure sans fuseau
        {"filter[name]": ""},
        {"filter[name][in]": ",".join(str(i) for i in range(51))},
        {"sort": "total_ttc"},  # tri interdit
        {"sort": "name,-name"},
        {"sort": "name; DROP TABLE x"},
        {"sort": "-"},
        {"sort": "name,id,updated_at,id"},
        {"filter[name]": "a", "filter[name][eq]": "b"},
        {"filter[name": "a"},
        {"filter[NAME]": "a"},
    ],
)
def test_invalid_filters_and_sorts_are_rejected_without_echo(admin: Session, params: dict[str, str]) -> None:
    response = admin.get("/customers", params=params)
    assert response.status_code == 422, (params, response.text)
    assert response.json()["code"] in {"invalid_filter", "invalid_sort", "invalid_query"}
    for value in params.values():
        if len(value) > 3:
            assert value not in response.text  # la valeur recue n'est jamais renvoyee


def test_sql_injection_is_inert_over_http(admin: Session) -> None:
    attack = "x'; DROP TABLE ventes_customers; --"
    ids = make_customers(admin, [attack, "normal"])
    found = walk(admin, **{"filter[name]": attack})
    assert [i["partner"]["id"] for i in found] == [ids[0]]
    assert walk(admin, **{"filter[name][contains]": "' OR '1'='1"}) == []
    assert len(walk(admin)) == 2


def test_date_filter_on_invoices(admin: Session) -> None:
    [cid] = make_customers(admin, ["c"])
    for day in ("2026-12-01", "2026-12-10", "2026-12-20"):
        assert admin.post("/invoices", {"customer_id": cid, "invoice_date": day}).status_code == 201
    got = walk(admin, "/invoices", **{"filter[invoice_date][gte]": "2026-12-05", "filter[invoice_date][lte]": "2026-12-20"})
    assert [i["invoice_date"] for i in got] == ["2026-12-20", "2026-12-10"]  # tri par defaut : decroissant
    bad = admin.get("/invoices", params={"filter[invoice_date]": "2026/12/01"})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_filter"


def test_amounts_are_decimal_strings(admin: Session) -> None:
    [cid] = make_customers(admin, ["c"])
    response = admin.post("/payments", {"customer_id": cid, "amount": "12.50"}, headers={"Idempotency-Key": "k-amount"})
    assert response.status_code == 201
    amount = response.json()["amount"]
    assert amount == {"amount": "12.50", "currency": "USD"} and isinstance(amount["amount"], str)
    listed = walk(admin, "/payments")
    assert listed[0]["amount"]["amount"] == "12.50"


# ============================================================ UUID fournis par le client
def test_client_uuid_is_used_validated_and_unique(admin: Session) -> None:
    good = str(uuid.uuid4())
    created = admin.post("/customers", {"id": good, "name": "A"})
    assert created.status_code == 201 and created.json()["partner"]["id"] == good
    assert created.headers["ETag"] == '"v1"' and created.headers["Location"].endswith(good)
    assert admin.get(f"/customers/{good}").status_code == 200
    again = admin.post("/customers", {"id": good, "name": "B"})
    assert again.status_code == 409 and again.json()["code"] == "duplicate_id"
    assert admin.get(f"/customers/{good}").json()["partner"]["name"] == "A"  # rien d'ecrase
    for bad in (good.upper(), good.replace("-", ""), "not-a-uuid", "0" * 8 + "-0000-0000-0000-" + "0" * 12, " " + good, 123):
        response = admin.post("/customers", {"id": bad, "name": "X"})
        assert response.status_code in (422,), (bad, response.text)


# ============================================================ ETag / If-Match
def test_if_match_flow(admin: Session) -> None:
    [cid] = make_customers(admin, ["avant"])
    assert admin.get(f"/customers/{cid}").headers["ETag"] == '"v1"'
    ok = admin.put(f"/customers/{cid}", {"name": "apres"}, headers={"If-Match": '"v1"'})
    assert ok.status_code == 200 and ok.headers["ETag"] == '"v2"'
    stale = admin.put(f"/customers/{cid}", {"name": "perdu"}, headers={"If-Match": '"v1"'})
    assert stale.status_code == 412 and stale.json()["code"] == "version_conflict"
    assert stale.headers["ETag"] == '"v2"' and stale.json()["current_version"] == 2
    assert admin.get(f"/customers/{cid}").json()["partner"]["name"] == "apres"


def test_if_match_missing_malformed_weak_and_star(admin: Session) -> None:
    [cid] = make_customers(admin, ["n"])
    missing = admin.put(f"/customers/{cid}", {"name": "x"})
    assert missing.status_code == 428 and missing.json()["code"] == "precondition_required"
    for bad in ('v1', '"1"', 'W/"v1"', '"v1", "v2"', '"v0"', '"v-1"', '""'):
        response = admin.put(f"/customers/{cid}", {"name": "x"}, headers={"If-Match": bad})
        assert response.status_code == 400 and response.json()["code"] == "invalid_if_match", bad
    assert admin.put(f"/customers/{cid}", {"name": "etoile"}, headers={"If-Match": "*"}).status_code == 200


def test_if_match_on_unknown_resource_is_not_found(admin: Session) -> None:
    response = admin.put(f"/customers/{uuid.uuid4()}", {"name": "x"}, headers={"If-Match": '"v1"'})
    assert response.status_code == 404


def test_a_cross_company_if_match_cannot_touch_the_other_company(app: FastAPI) -> None:
    a, b = Session(app, ADMIN_A), Session(app, ADMIN_B)
    [cid] = make_customers(a, ["chez-a"])
    response = b.put(f"/customers/{cid}", {"name": "pirate"}, headers={"If-Match": '"v1"'})
    assert response.status_code == 404
    assert a.get(f"/customers/{cid}").json()["partner"]["name"] == "chez-a"


def test_soft_delete_over_http(admin: Session) -> None:
    [cid] = make_customers(admin, ["c"])
    invoice = admin.post("/invoices", {"customer_id": cid}).json()
    iid = invoice["id"]
    assert admin.delete(f"/invoices/{iid}", headers={"If-Match": '"v9"'}).status_code == 412
    assert admin.delete(f"/invoices/{iid}", headers={"If-Match": '"v1"'}).status_code == 204
    assert walk(admin, "/invoices") == []
    assert admin.delete(f"/invoices/{iid}").status_code == 404


def test_listing_items_carry_the_current_etag(admin: Session) -> None:
    [cid] = make_customers(admin, ["a"])
    admin.put(f"/customers/{cid}", {"name": "b"}, headers={"If-Match": '"v1"'})
    [item] = walk(admin)
    assert item["version"] == 2 and item["etag"] == '"v2"'


# ============================================================ idempotence
def test_double_submit_creates_one_and_replays_the_same_response(admin: Session) -> None:
    headers = {"Idempotency-Key": "cle-1"}
    first = admin.post("/customers", {"name": "unique"}, headers=headers)
    second = admin.post("/customers", {"name": "unique"}, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json() and second.headers["ETag"] == first.headers["ETag"]
    assert second.headers["Idempotent-Replayed"] == "true" and "Idempotent-Replayed" not in first.headers
    assert len(walk(admin)) == 1


def test_same_key_with_different_body_is_rejected(admin: Session) -> None:
    headers = {"Idempotency-Key": "cle-2"}
    assert admin.post("/customers", {"name": "un"}, headers=headers).status_code == 201
    other = admin.post("/customers", {"name": "deux"}, headers=headers)
    assert other.status_code == 422 and other.json()["code"] == "idempotency_key_reuse"
    assert admin.post("/invoices", {"customer_id": "x"}, headers=headers).status_code == 422  # autre chemin
    assert len(walk(admin)) == 1


def test_json_key_order_does_not_change_the_request_identity(admin: Session) -> None:
    key = {"Idempotency-Key": "cle-3"}
    uid = str(uuid.uuid4())
    one = admin.post("/customers", {"id": uid, "name": "n"}, headers=key)
    two = admin.post("/customers", {"name": "n", "id": uid}, headers=key)
    assert one.status_code == 201 and two.status_code == 201 and two.headers.get("Idempotent-Replayed") == "true"


def test_required_key_and_invalid_keys(admin: Session) -> None:
    [cid] = make_customers(admin, ["c"])
    missing = admin.post("/payments", {"customer_id": cid})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency_key_required"
    for bad in ("", "a b", "x" * 256):
        response = admin.post("/payments", {"customer_id": cid}, headers={"Idempotency-Key": bad})
        assert response.status_code == 400, bad
    assert walk(admin, "/payments") == []


def test_failed_operation_is_not_cached_and_can_be_retried(admin: Session) -> None:
    uid = str(uuid.uuid4())
    assert admin.post("/customers", {"id": uid, "name": "A"}).status_code == 201
    headers = {"Idempotency-Key": "cle-4"}
    first = admin.post("/customers", {"id": uid, "name": "A"}, headers=headers)
    assert first.status_code == 409 and first.json()["code"] == "duplicate_id"
    second = admin.post("/customers", {"id": uid, "name": "A"}, headers=headers)
    # reexecutee (erreur metier a nouveau), ni rejouee ni bloquee par une reservation orpheline
    assert second.status_code == 409 and second.json()["code"] == "duplicate_id"
    assert "Idempotent-Replayed" not in second.headers
    assert len(walk(admin)) == 1


def test_replay_survives_a_server_restart(world: World, app: FastAPI) -> None:
    first_session = Session(app, ADMIN_A)
    headers = {"Idempotency-Key": "cle-5"}
    first = first_session.post("/customers", {"name": "persiste"}, headers=headers)
    restarted = build_app(world, d3_router())  # nouvelle application, nouveaux objets, memes bases
    second_session = Session(restarted, ADMIN_A)
    second = second_session.post("/customers", {"name": "persiste"}, headers=headers)
    assert second.json() == first.json() and second.headers["Idempotent-Replayed"] == "true"
    assert len(walk(second_session)) == 1


def test_same_key_in_two_companies_is_independent(app: FastAPI) -> None:
    a, b = Session(app, ADMIN_A), Session(app, ADMIN_B)
    key = {"Idempotency-Key": "cle-commune"}
    ra = a.post("/customers", {"name": "du-a"}, headers=key)
    rb = b.post("/customers", {"name": "du-b"}, headers=key)
    assert ra.status_code == rb.status_code == 201  # ni conflit ni rejeu croise
    assert "Idempotent-Replayed" not in rb.headers and rb.json()["partner"]["name"] == "du-b"
    assert [i["partner"]["name"] for i in walk(a)] == ["du-a"]
    assert [i["partner"]["name"] for i in walk(b)] == ["du-b"]


def test_two_simultaneous_requests_with_the_same_key(app: FastAPI) -> None:
    first, second = Session(app, ADMIN_A), Session(app, ADMIN_A)
    key = {"Idempotency-Key": "cle-lente"}
    results: dict[str, Any] = {}

    def run_first() -> None:
        results["first"] = first.post("/slow", {}, headers=key)

    thread = threading.Thread(target=run_first)
    thread.start()
    assert SLOW_ENTERED.wait(timeout=10)
    concurrent = second.post("/slow", {}, headers=key)  # la premiere est encore en cours
    assert concurrent.status_code == 409 and concurrent.json()["code"] == "idempotency_in_progress"
    assert concurrent.headers["Retry-After"] == "1"
    SLOW_GATE.set()
    thread.join(timeout=10)
    assert results["first"].status_code == 201
    replay = second.post("/slow", {}, headers=key)
    assert replay.status_code == 201 and replay.json() == results["first"].json()
    assert replay.headers["Idempotent-Replayed"] == "true"


def test_same_uuid_in_two_companies_and_deletions_do_not_cross(app: FastAPI) -> None:
    """Chaque entreprise a sa base : un meme UUID y est valide, et une suppression logique reste locale."""
    a, b = Session(app, ADMIN_A), Session(app, ADMIN_B)
    shared = str(uuid.uuid4())
    for s in (a, b):
        assert s.post("/customers", {"id": shared, "name": "meme-id"}).status_code == 201
        assert s.post("/invoices", {"id": shared, "customer_id": shared}).status_code == 201
    assert a.delete(f"/invoices/{shared}").status_code == 204
    assert walk(a, "/invoices") == []
    assert [i["id"] for i in walk(b, "/invoices")] == [shared]
    assert b.delete(f"/invoices/{shared}", headers={"If-Match": '"v1"'}).status_code == 204
