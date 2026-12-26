"""Brique H2 : routes des modèles (droits, modules actifs, isolation, contrats)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.api.guards import tenant_routes
from vorpal.plateforme.api.routes import import_templates
from vorpal.plateforme.imports.readers import read_file

box = aw.box
strategy = aw.strategy
world = aw.world

LIST = "/api/v1/imports/templates"
MAPPING = "/api/v1/imports/mapping"


def activate(world: World, acme: list[str], beta: list[str]) -> None:
    for company, modules in ((world.company_a, acme), (world.company_b, beta)):
        set_company(world.control, company, modules_actifs=modules)
        world.runtime.invalidate(company)


def client_of(world: World, email: str = ADMIN_A) -> tuple[TestClient, dict[str, str]]:
    client = new_client(build_app(world, import_templates.router))
    return client, csrf_headers(login_ok(client, email))


def ids(client: TestClient) -> list[str]:
    return [t["id"] for t in client.get(LIST).json()["templates"]]


def ask(client: TestClient, csrf: dict[str, str], template: str, **extra: Any) -> Any:
    body = {"template": template, "headers": ["Nom", "Couleur"], **extra}
    return client.post(MAPPING, json=body, headers=csrf)


def test_each_company_only_gets_the_templates_of_its_running_modules(world: World) -> None:
    activate(world, ["ventes", "achats", "stock"], ["stock"])
    a, headers_a = client_of(world, ADMIN_A)
    b, headers_b = client_of(world, ADMIN_B)
    assert ids(a) == ["customers", "suppliers", "articles"]
    assert ids(b) == ["articles"]
    for model in ids(a):
        response = a.get(f"{LIST}/{model}", params={"lang": "en"})
        assert response.status_code == 200, response.text
        assert response.headers["content-disposition"].startswith('attachment; filename="template_')
        assert read_file(response.content, "m.xlsx").sheets[0].headers
        assert ask(a, headers_a, model).status_code == 200
    for model in ("customers", "suppliers", "inconnu"):
        assert_problem(b.get(f"{LIST}/{model}"), 404, "template_not_found")
    assert_problem(ask(b, headers_b, "customers"), 404, "template_not_found")


def test_no_active_module_gives_an_empty_list(world: World) -> None:
    client, _ = client_of(world)
    assert ids(client) == []
    assert_problem(client.get(f"{LIST}/customers"), 404, "template_not_found")


def test_mapping_response_and_refusals(world: World) -> None:
    activate(world, ["ventes"], [])
    client, headers = client_of(world)
    body = ask(client, headers, "customers").json()
    assert body["complete"] is True and body["unmatched"] == [{"index": 1, "header": "Couleur"}]
    assert_problem(ask(client, headers, "customers", choices={"name": 9}), 422, "invalid_mapping")
    for bad in ({"choices": {"name": "0"}}, {"headers": ["x"] * 101}, {"entreprise": "beta"}):
        assert ask(client, headers, "customers", **bad).status_code == 422
    assert client.get(f"{LIST}/customers", params={"lang": "de"}).status_code == 422


def test_every_route_is_guarded(world: World) -> None:
    activate(world, ["ventes"], ["ventes"])
    app = build_app(world, import_templates.router)
    rows = [r for r in tenant_routes(app) if r.path.startswith("/api/v1/imports/")]
    assert len(rows) == 3 and all(r.permissions == ("plateforme.import",) for r in rows)
    paths = [("GET", LIST), ("GET", f"{LIST}/customers"), ("POST", MAPPING)]
    payload = {"template": "customers", "headers": []}
    anonymous = new_client(app)
    nobody, nobody_headers = client_of(world, NOBODY_A)
    for method, path in paths:
        kwargs: dict[str, Any] = {"json": payload} if method == "POST" else {}
        assert_problem(anonymous.request(method, path, **kwargs), 401, "session_required")
        assert_problem(nobody.request(method, path, headers=nobody_headers, **kwargs), 403, "permission_denied")
    a, headers_a = client_of(world, ADMIN_A)
    assert_problem(a.post(MAPPING, json=payload), 403, "csrf_failed")
    b, headers_b = client_of(world, ADMIN_B)
    set_company(world.control, world.company_b, statut="suspendue")
    world.runtime.invalidate(world.company_b)
    for method, path in paths:
        kwargs = {"json": payload} if method == "POST" else {}
        assert_problem(b.request(method, path, headers=headers_b, **kwargs), 403, "company_suspended")
        assert a.request(method, path, headers=headers_a, **kwargs).status_code == 200
