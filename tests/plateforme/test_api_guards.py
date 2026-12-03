"""Brique D2 : « aucune route sans garde » (test automatique) et composition de l'application protégée."""

from __future__ import annotations

from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import World, build_app, login, new_client
from vorpal.plateforme.api.app import API_PREFIX, create_app
from vorpal.plateforme.api.composition import create_secured_app
from vorpal.plateforme.api.deps import Access, Principal, require_permission, require_session
from vorpal.plateforme.api.guards import (
    PUBLIC_ROUTES,
    GuardSpec,
    RouteGuardError,
    assert_routes_guarded,
    audit_routes,
    register_router,
    route_table,
    tenant_routes,
)
from vorpal.plateforme.api.routes import auth
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.security.rbac import known_permissions
from vorpal.plateforme.settings import ApiSettings

# Fixtures de api_world (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world

KNOWN = known_permissions(load_catalog())
SESSION = require_session()


def secured_without_services(*routers: APIRouter) -> FastAPI:
    """Application D1 + routeur d'authentification, sans services (pour auditer la table des routes)."""
    all_routers = [auth.router, *routers]
    app = create_app(ApiSettings(), routers=all_routers)
    for router in all_routers:
        register_router(app, router, API_PREFIX)
    return app


# -- la table des routes ----------------------------------------------------------------------------------
def test_a_router_included_without_being_registered_is_reported() -> None:
    router = APIRouter()

    @router.get("/clandestine")
    def clandestine() -> dict[str, str]:
        return {"x": "y"}

    app = create_app(ApiSettings(), routers=[auth.router, router])
    register_router(app, auth.router, API_PREFIX)
    problems = audit_routes(app, KNOWN)
    assert "route sans garde : * <routeur inclus hors audit>" in problems


def test_the_real_auth_routes_are_all_guarded_except_the_public_ones() -> None:
    app = secured_without_services(aw.notes_router())
    assert audit_routes(app, KNOWN) == []
    public = {r.key for r in route_table(app) if not r.guards}
    assert public == PUBLIC_ROUTES


def test_tenant_routes_are_the_ones_that_open_a_company() -> None:
    app = secured_without_services(aw.notes_router())
    labels = {r.label for r in tenant_routes(app)}
    assert labels == {"GET /api/v1/notes/{note_id}", "POST /api/v1/notes", "GET /api/v1/whoami"}
    by_label = {r.label: r for r in tenant_routes(app)}
    assert by_label["GET /api/v1/notes/{note_id}"].permissions == ("ventes.view",)
    assert by_label["GET /api/v1/notes/{note_id}"].path_params == ("note_id",)
    assert by_label["GET /api/v1/whoami"].permissions == ()


def test_session_guards_are_not_tenant_scoped() -> None:
    assert not GuardSpec("session").tenant_scoped
    assert GuardSpec("company").tenant_scoped and GuardSpec("permission", "ventes.view").tenant_scoped


def test_an_unguarded_route_is_reported() -> None:
    router = APIRouter()

    @router.get("/ouverte")
    def ouverte() -> dict[str, str]:
        return {"x": "y"}

    app = secured_without_services(router)
    assert audit_routes(app, KNOWN) == ["route sans garde : GET /api/v1/ouverte"]
    with pytest.raises(RouteGuardError, match="GET /api/v1/ouverte"):
        assert_routes_guarded(app, KNOWN)


def test_a_route_guarded_by_a_session_only_is_accepted() -> None:
    router = APIRouter()

    @router.get("/privee")
    def privee(principal: Annotated[Principal, Depends(SESSION)]) -> dict[str, str]:
        return {"email": principal.email}

    assert audit_routes(secured_without_services(router), KNOWN) == []


def test_an_unknown_permission_is_reported() -> None:
    router = APIRouter()

    @router.get("/inconnue")
    def inconnue(
        access: Annotated[Access, Depends(require_permission("ventes.inexistante"))],
    ) -> dict[str, str]:
        return {"slug": access.tenant.slug}

    problems = audit_routes(secured_without_services(router), KNOWN)
    assert problems == ["permission inconnue « ventes.inexistante » : GET /api/v1/inconnue"]


def test_a_stale_public_entry_is_reported() -> None:
    app = secured_without_services()
    problems = audit_routes(app, KNOWN, PUBLIC_ROUTES | {("GET", "/api/v1/disparue")})
    assert problems == ["entrée publique sans route : GET /api/v1/disparue"]


def test_a_mounted_sub_application_cannot_hide_unguarded_routes() -> None:
    app = secured_without_services()
    app.mount("/cache", FastAPI())
    assert audit_routes(app, KNOWN) == ["route sans garde : * /cache"]


def test_invalid_permission_syntax_is_refused_at_declaration() -> None:
    for bad in ("ventes", "Ventes.view", "ventes.", "ventes.view.all", ""):
        with pytest.raises(ValueError, match="Permission invalide"):
            require_permission(bad)


# -- composition ---------------------------------------------------------------------------------------------
def test_secured_app_refuses_to_start_with_an_unguarded_route(world: World) -> None:
    router = APIRouter()

    @router.get("/ouverte")
    def ouverte() -> dict[str, str]:
        return {"x": "y"}

    with pytest.raises(RouteGuardError, match="route sans garde"):
        create_secured_app(world.services, ApiSettings(), routers=[router])


def test_secured_app_refuses_an_unknown_permission(world: World) -> None:
    router = APIRouter()

    @router.get("/inconnue")
    def inconnue(
        access: Annotated[Access, Depends(require_permission("ventes.inexistante"))],
    ) -> dict[str, str]:
        return {"slug": access.tenant.slug}

    with pytest.raises(RouteGuardError, match="permission inconnue"):
        create_secured_app(world.services, ApiSettings(), routers=[router])


def test_probes_and_schema_stay_public_in_the_secured_app(world: World) -> None:
    client = new_client(build_app(world))
    assert client.get("/healthz").status_code == 200
    ready = client.get("/readyz")
    assert ready.status_code == 200 and ready.json()["checks"] == {"control_database": "ok"}
    schema = client.get("/api/v1/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    for path in ("/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/auth/me"):
        assert path in paths


def test_published_login_contract_has_no_company_identifier() -> None:
    schema = secured_without_services().openapi()
    login_body = schema["components"]["schemas"]["LoginRequest"]
    assert login_body["additionalProperties"] is False
    assert set(login_body["properties"]) == {
        "email", "password", "entreprise", "totp_code", "device_id", "trust_device",
    }  # fmt: skip
    session_fields = set(schema["components"]["schemas"]["SessionOut"]["properties"])
    assert not {"token", "session_token", "session_id"} & session_fields  # le jeton reste dans le cookie


def test_services_are_required_and_the_error_is_a_problem() -> None:
    client = new_client(secured_without_services())
    response = login(client, "a@exemple.cd")
    assert_problem(response, 503, "service_unavailable")
    assert_problem(client.get(aw.ME), 503, "service_unavailable")
