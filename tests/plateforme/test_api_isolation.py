"""Brique D2 : MATRICE D'ISOLATION générée depuis la table des routes (R5, R6).

Pour CHAQUE route liée à une entreprise (``guards.tenant_routes``), sans écrire de cas à la main :

1. sans session : refusée (401) ;
2. utilisateur de acme sur SES ressources : acceptée ;
3. utilisateur de acme sur les ressources de beta (et l'inverse) : refusée, sans fuite de données ;
4. rôle sans la permission exigée : refusée (403 ``permission_denied``) ;
5. entreprise suspendue : refusée (403 ``company_suspended``), l'autre entreprise n'est pas touchée.

Une route d'une brique future (D5, D6...) qui s'ajoute à l'application entre d'elle-même dans la matrice ;
si elle a un paramètre de chemin inconnu ou un corps non décrit, le test échoue et dit quoi compléter.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    NOTE_A,
    NOTE_B,
    TEXT_A,
    TEXT_B,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.api.guards import RouteInfo, tenant_routes
from vorpal.plateforme.api.routes import imports

# Fixtures de api_world (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world

# Valeurs des paramètres de chemin : ressource d'acme / ressource de beta.
PARAMS: dict[str, tuple[str, str]] = {"note_id": (NOTE_A, NOTE_B)}
# Corps des requêtes non sûres, par (méthode, chemin).
BODIES: dict[tuple[str, str], dict[str, Any]] = {("POST", "/api/v1/notes"): {"texte": "essai"}}
FORBIDDEN_TEXTS = (TEXT_A, TEXT_B)
# Corps multipart (H1) : l'analyse d'un fichier.
FILES: dict[tuple[str, str], tuple[str, bytes]] = {
    ("POST", "/api/v1/imports/inspect"): ("essai.csv", b"a;b\n1;2\n")
}


def fill(row: RouteInfo, side: int) -> str:
    path = row.path
    for name in row.path_params:
        assert name in PARAMS, f"{row.label} : paramètre « {name} » absent de PARAMS (matrice d'isolation)"
        path = path.replace("{" + name + "}", PARAMS[name][side])
    return path


def send(client: TestClient, row: RouteInfo, path: str, csrf: str | None = None) -> Any:
    kwargs: dict[str, Any] = {}
    if row.key in FILES:
        kwargs["files"] = {"file": FILES[row.key]}
    elif row.method not in ("GET", "DELETE"):
        assert row.key in BODIES, f"{row.label} : corps absent de BODIES (matrice d'isolation)"
        kwargs["json"] = BODIES[row.key]
    if csrf is not None:
        kwargs["headers"] = csrf_headers(csrf)
    return client.request(row.method, path, **kwargs)


def logged_in(app: FastAPI, email: str) -> tuple[TestClient, str]:
    client = new_client(app)
    return client, login_ok(client, email)


def test_the_matrix_is_not_empty_and_covers_every_kind_of_guard(world: World) -> None:
    rows = tenant_routes(build_app(world, imports.router))
    assert len(rows) >= 3
    assert any(r.permissions for r in rows) and any(not r.permissions for r in rows)
    assert any(r.method == "POST" for r in rows) and any(r.path_params for r in rows)


def test_every_tenant_route_refuses_anonymous_callers(world: World) -> None:
    app = build_app(world, imports.router)
    anonymous = new_client(app)
    for row in tenant_routes(app):
        assert_problem(send(anonymous, row, fill(row, 0)), 401, "session_required")


def test_every_tenant_route_answers_the_owner_company_only(world: World) -> None:
    app = build_app(world, imports.router)
    for email, own, foreign in ((ADMIN_A, 0, 1), (ADMIN_B, 1, 0)):
        client, csrf = logged_in(app, email)
        for row in tenant_routes(app):
            mine = send(client, row, fill(row, own), csrf)
            assert mine.status_code in (200, 201), f"{email} {row.label} : {mine.text}"
            if not row.path_params:
                continue  # pas de ressource désignée : rien à viser chez l'autre entreprise
            theirs = send(client, row, fill(row, foreign), csrf)
            assert theirs.status_code in (403, 404), f"FUITE {email} {row.label} : {theirs.text}"
            assert not any(secret in theirs.text for secret in FORBIDDEN_TEXTS)
            assert theirs.headers["content-type"].startswith("application/problem+json")


def test_every_permission_guarded_route_refuses_a_role_without_the_permission(world: World) -> None:
    app = build_app(world, imports.router)
    client, csrf = logged_in(app, NOBODY_A)
    checked = 0
    for row in tenant_routes(app):
        if not row.permissions:
            continue
        denied = send(client, row, fill(row, 0), csrf)
        body = assert_problem(denied, 403, "permission_denied")
        assert body["permission"] == row.permissions[0]
        checked += 1
    assert checked >= 2


def test_every_tenant_route_refuses_a_suspended_company_and_spares_the_other(world: World) -> None:
    app = build_app(world, imports.router)
    a, csrf_a = logged_in(app, ADMIN_A)
    b, csrf_b = logged_in(app, ADMIN_B)
    set_company(world.control, world.company_b, statut="suspendue")
    world.runtime.invalidate(world.company_b)
    for row in tenant_routes(app):
        assert_problem(send(b, row, fill(row, 1), csrf_b), 403, "company_suspended")
        assert send(a, row, fill(row, 0), csrf_a).status_code in (200, 201)
