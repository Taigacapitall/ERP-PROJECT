"""Brique E3 : route ``GET /api/v1/navigation`` et calcul de la navigation (ADR-025).

Couvre : la matrice rôle x module (rôles du fichier RÉEL ``default_roles.json``), l'activation par entreprise,
l'état des modules, l'isolation entre entreprises, les refus de la garde, la règle du droit de consultation
(piège ``comptabilite`` -> ``compta.view``) et l'absence d'import de module métier.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    MULTI,
    NOBODY_A,
    READER_A,
    TEMP,
    World,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.api_world import build_app as build_base_app
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.test_runtime import RecordingStrategy, make_runtime, set_company
from vorpal.core.module import BaseModule
from vorpal.plateforme.api.guards import tenant_routes
from vorpal.plateforme.api.routes import navigation as navigation_routes
from vorpal.plateforme.catalog import CatalogEntry, NavItem, load_catalog
from vorpal.plateforme.control.models import Appartenance, Role
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.navigation import view_permission, visible_navigation
from vorpal.plateforme.security.rbac import DEFAULT_ROLES_PATH
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.runtime import default_module_factory

# Fixtures de api_world (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world

NAVIGATION = "/api/v1/navigation"


def build_app(world: World, *extra: Any) -> FastAPI:
    """Application d'essai AVEC la route de navigation (api_world ne la monte pas : d'autres tests comptent les routes)."""
    return build_base_app(world, navigation_routes.router, *extra)


VENTES_ROUTES = [
    "/ventes/clients",
    "/ventes/devis",
    "/ventes/commandes",
    "/ventes/factures",
    "/ventes/paiements",
    "/ventes/impayes",
]
ROLE_FILE: dict[str, Any] = json.loads(DEFAULT_ROLES_PATH.read_text(encoding="utf-8"))


def activate(world: World, *, acme: list[str], beta: list[str]) -> None:
    """Modules activés par entreprise (par défaut les entreprises d'essai n'en ont aucun)."""
    set_company(world.control, world.company_a, modules_actifs=acme)
    set_company(world.control, world.company_b, modules_actifs=beta)
    world.runtime.invalidate(world.company_a)
    world.runtime.invalidate(world.company_b)


def fetch(app: FastAPI, email: str) -> Any:
    client = new_client(app)
    login_ok(client, email)
    return client.get(NAVIGATION)


def ids(body: Mapping[str, Any]) -> list[str]:
    return [m["id"] for m in body["modules"]]


def ventes(body: Mapping[str, Any]) -> dict[str, Any]:
    return next(m for m in body["modules"] if m["id"] == "ventes")


# -- contrat de la réponse --------------------------------------------------------------------------------
def test_admin_with_ventes_gets_the_six_entries_with_both_languages(world: World) -> None:
    activate(world, acme=["ventes", "achats"], beta=["achats"])
    response = fetch(build_app(world), ADMIN_A)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"entreprise", "modules"}
    assert body["entreprise"] == "acme"
    assert ids(body) == ["ventes", "achats"]
    module = ventes(body)
    assert set(module) == {"id", "label", "maturity", "items"}
    assert module["label"] == {"fr": "Ventes", "en": "Sales"}
    assert module["maturity"] == "beta"
    assert [item["route"] for item in module["items"]] == VENTES_ROUTES
    assert module["items"][0] == {
        "route": "/ventes/clients",
        "label": {"fr": "Clients", "en": "Customers"},
    }
    assert all(set(item) == {"route", "label"} for item in module["items"])


def test_the_response_exposes_no_identifier_secret_or_permission(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    text = fetch(build_app(world), ADMIN_A).text
    for forbidden in (world.company_a, world.company_b, "ventes.view", "permission", "csrf"):
        assert forbidden not in text


def test_the_response_is_never_cached(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    response = fetch(build_app(world), ADMIN_A)
    assert "no-store" in response.headers["cache-control"]


# -- matrice rôle x module (fichier réel) ----------------------------------------------------------------------
def _roles_with_ventes_view() -> dict[str, bool]:
    expected: dict[str, bool] = {}
    for role in ROLE_FILE["roles"]:
        expected[role["code"]] = (
            bool(role.get("all_permissions")) or "ventes.view" in role["permissions"]
        )
    return expected


def test_the_role_file_matches_the_documented_expectations() -> None:
    """Garde-fou : si la matrice des rôles change, ce test oblige à relire la navigation."""
    assert _roles_with_ventes_view() == {
        "proprietaire": True,  # all_permissions, pas une liste
        "administrateur": True,
        "comptable": True,
        "vendeur": True,
        "acheteur": False,
        "magasinier": False,
        "lecteur": True,
    }


@pytest.mark.parametrize("code", list(_roles_with_ventes_view()))
def test_ventes_is_shown_exactly_to_the_roles_that_hold_ventes_view(
    world: World, code: str
) -> None:
    activate(world, acme=["ventes", "achats"], beta=[])
    email = f"{code}@role.exemple.cd"
    with Session(world.control) as db:
        role = db.scalars(select(Role).where(Role.entreprise_id.is_(None), Role.code == code)).one()
        user = create_user(
            db, email=email, nom=code, password=GOOD_PASSWORD, hasher=world.services.hasher
        )
        db.add(Appartenance(utilisateur_id=user.id, entreprise_id=world.company_a, role_id=role.id))
        db.commit()
    response = fetch(build_app(world), email)
    assert response.status_code == 200, response.text
    assert ("ventes" in ids(response.json())) is _roles_with_ventes_view()[code]


def test_a_role_without_any_permission_sees_an_empty_navigation(world: World) -> None:
    activate(world, acme=["ventes", "achats"], beta=[])
    response = fetch(build_app(world), NOBODY_A)
    assert response.status_code == 200
    assert response.json()["modules"] == []


def test_the_reader_sees_ventes_whatever_the_create_right(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    body = fetch(build_app(world), READER_A).json()
    assert [i["route"] for i in ventes(body)["items"]] == VENTES_ROUTES


# -- activation par entreprise, isolation ----------------------------------------------------------------------
def test_a_module_not_activated_for_the_company_has_no_entry(world: World) -> None:
    activate(world, acme=["achats"], beta=["achats"])
    assert ids(fetch(build_app(world), ADMIN_A).json()) == ["achats"]  # pas de Ventes


def test_two_companies_with_different_modules_get_different_results(world: World) -> None:
    activate(world, acme=["ventes", "achats"], beta=["achats"])
    app = build_app(world)
    assert ids(fetch(app, ADMIN_A).json()) == ["ventes", "achats"]
    other = fetch(app, ADMIN_B).json()
    assert other["entreprise"] == "beta" and ids(other) == ["achats"]


def test_the_same_user_gets_the_navigation_of_the_company_of_the_session(world: World) -> None:
    """Multi-entreprises : lecteur d'acme (avec Ventes), administrateur de beta (sans Ventes)."""
    activate(world, acme=["ventes", "achats"], beta=["achats"])
    app = build_app(world)
    client = new_client(app)
    csrf = login_ok(client, MULTI, entreprise="acme")
    assert ids(client.get(NAVIGATION).json()) == ["ventes", "achats"]
    switched = client.post(
        "/api/v1/auth/company", json={"entreprise": "beta"}, headers=csrf_headers(csrf)
    )
    assert switched.status_code == 200, switched.text
    other = client.get(NAVIGATION).json()  # rien de l'entreprise précédente
    assert other["entreprise"] == "beta" and ids(other) == ["achats"]
    back = client.post(
        "/api/v1/auth/company",
        json={"entreprise": "acme"},
        headers=csrf_headers(switched.json()["csrf_token"]),
    )
    assert back.status_code == 200
    assert ids(client.get(NAVIGATION).json()) == ["ventes", "achats"]


def test_a_company_cannot_be_designated_by_a_parameter(world: World) -> None:
    activate(world, acme=["ventes"], beta=["ventes"])
    app = build_app(world)
    client = new_client(app)
    login_ok(client, ADMIN_B)
    for query in (
        f"?entreprise={world.company_a}",
        "?entreprise=acme",
        f"?entreprise_id={world.company_a}",
    ):
        response = client.get(NAVIGATION + query)
        assert response.status_code == 200
        assert len(ventes(response.json())["items"]) == 6  # ignoré : c'est la session qui décide


# -- état des modules ------------------------------------------------------------------------------------------
def test_a_module_that_failed_to_start_has_no_entry(
    world: World, strategy: RecordingStrategy, box: SecretBox
) -> None:
    def failing(entry: CatalogEntry, cls: type[BaseModule]) -> BaseModule:
        if entry.name != "ventes":
            return default_module_factory(entry, cls)

        def install(self: BaseModule, ctx: Any) -> None:
            raise RuntimeError("échec voulu")

        return default_module_factory(entry, type("VentesEnPanne", (cls,), {"install": install}))

    activate(world, acme=["ventes", "achats"], beta=[])
    runtime = make_runtime(world.control, strategy, box, world.clock, module_factory=failing)
    try:
        services = dataclasses.replace(world.services, runtime=runtime)
        app = build_app(dataclasses.replace(world, services=services, runtime=runtime))
        client = new_client(app)
        login_ok(client, ADMIN_A)
        with runtime.acquire(world.company_a) as tenant:
            assert (
                tenant.module_states["ventes"] == "FAILED"
            )  # la condition du test est bien remplie
        response = client.get(NAVIGATION)
        assert response.status_code == 200, response.text
        assert ids(response.json()) == ["achats"]  # Ventes en panne : aucune entrée
    finally:
        runtime.close()


# -- refus de la garde --------------------------------------------------------------------------------------
def test_without_a_session_the_route_answers_401(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    assert_problem(new_client(build_app(world)).get(NAVIGATION), 401, "session_required")


def test_with_a_temporary_password_the_route_is_refused(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    client = new_client(build_app(world))
    assert aw.login(client, TEMP, world.temp_password).status_code == 200
    assert_problem(client.get(NAVIGATION), 403, "password_change_required")


def test_a_session_without_company_is_refused(world: World) -> None:
    activate(world, acme=["ventes"], beta=["ventes"])
    client = new_client(build_app(world))
    response = aw.login(client, MULTI)  # deux entreprises : le client doit choisir
    assert response.status_code == 200 and response.json()["entreprise"] is None
    assert_problem(client.get(NAVIGATION), 403, "company_required")


def test_a_suspended_company_is_refused_and_the_other_is_not_affected(world: World) -> None:
    activate(world, acme=["ventes"], beta=["ventes"])
    app = build_app(world)
    a, b = new_client(app), new_client(app)
    login_ok(a, ADMIN_A)
    login_ok(b, ADMIN_B)
    set_company(world.control, world.company_b, statut="suspendue")
    world.runtime.invalidate(world.company_b)
    assert_problem(b.get(NAVIGATION), 403, "company_suspended")
    assert a.get(NAVIGATION).status_code == 200


def test_the_route_enters_the_isolation_matrix_by_itself(world: World) -> None:
    rows = {row.key: row for row in tenant_routes(build_app(world))}
    row = rows[("GET", NAVIGATION)]
    assert row.tenant_scoped and row.permissions == () and row.path_params == ()


# -- calcul pur et règle du droit ------------------------------------------------------------------------------
def entry(
    name: str,
    *,
    permissions: tuple[str, ...],
    routes: tuple[str, ...] = (),
    maturity: Any = "beta",
    depends: tuple[str, ...] = (),
) -> CatalogEntry:
    return CatalogEntry(
        name=name,
        module_path=f"vorpal.modules.{name}.module",
        class_name="Fake",
        labels={"fr": name.title(), "en": name.upper()},
        maturity=maturity,
        depends=depends,
        permissions=permissions,
        navigation=tuple(NavItem(r, {"fr": r, "en": r}) for r in routes),
    )


class Fake(BaseModule):
    pass


def run(entries: list[CatalogEntry], running: list[str], granted: set[str]) -> list[str]:
    result = visible_navigation(entries, {name: Fake for name in running}, lambda p: p in granted)
    return [m.id for m in result]


def test_the_view_permission_is_read_from_the_entry_not_from_the_module_name() -> None:
    catalog = {e.name: e for e in load_catalog()}
    assert (
        view_permission(catalog["comptabilite"]) == "compta.view"
    )  # piège : pas « comptabilite.view »
    assert view_permission(catalog["ventes"]) == "ventes.view"
    assert view_permission(catalog["comptabilite_odoo"]) is None


def test_accounting_is_shown_with_compta_view_and_not_with_a_name_derived_permission() -> None:
    entries = [
        entry(
            "comptabilite",
            permissions=("compta.view", "compta.post"),
            routes=("/comptabilite/journal",),
        )
    ]
    assert run(entries, ["comptabilite"], {"compta.view"}) == ["comptabilite"]
    assert run(entries, ["comptabilite"], {"comptabilite.view"}) == []
    assert run(entries, ["comptabilite"], {"compta.post"}) == []


def test_a_module_without_a_view_permission_is_never_shown() -> None:
    entries = [entry("sansvue", permissions=("sansvue.create",), routes=("/sansvue/a",))]
    assert run(entries, ["sansvue"], {"sansvue.create"}) == []


def test_a_module_with_two_view_permissions_is_ambiguous_and_hidden() -> None:
    entries = [entry("deux", permissions=("deux.view", "autre.view"), routes=("/deux/a",))]
    assert run(entries, ["deux"], {"deux.view", "autre.view"}) == []


def test_a_module_that_is_not_running_is_hidden_even_if_the_user_may_see_it() -> None:
    entries = [entry("ventes", permissions=("ventes.view",), routes=("/ventes/a",))]
    assert run(entries, [], {"ventes.view"}) == []


def test_a_module_whose_dependency_is_not_running_is_hidden() -> None:
    entries = [
        entry("base", permissions=("base.view",), routes=("/base/a",)),
        entry("suite", permissions=("suite.view",), routes=("/suite/a",), depends=("base",)),
    ]
    both = {"base.view", "suite.view"}
    assert run(entries, ["base", "suite"], both) == ["base", "suite"]
    assert run(entries, ["suite"], both) == []


def test_maturity_and_archiving_are_still_decided_by_the_catalog() -> None:
    entries = [
        entry("exp", permissions=("exp.view",), routes=("/exp/a",), maturity="experimental"),
        entry("vieux", permissions=("vieux.view",), routes=(), maturity="archived"),
        entry("stable", permissions=("stable.view",), routes=("/stable/a",), maturity="stable"),
    ]
    granted = {"exp.view", "vieux.view", "stable.view"}
    assert run(entries, ["exp", "vieux", "stable"], granted) == ["stable"]


def test_a_module_without_navigation_entries_does_not_appear() -> None:
    entries = [entry("achats", permissions=("stock.view",))]
    assert run(entries, ["achats"], {"stock.view"}) == []


def test_services_without_entries_give_an_empty_navigation_fail_closed(world: World) -> None:
    activate(world, acme=["ventes"], beta=[])
    services = dataclasses.replace(world.services, entries=())
    app = build_app(dataclasses.replace(world, services=services))
    assert fetch(app, ADMIN_A).json()["modules"] == []


def test_the_navigation_code_imports_no_business_module() -> None:
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "vorpal" / "plateforme"
    for relative in ("navigation.py", "api/routes/navigation.py"):
        tree = ast.parse((root / relative).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            assert not any(n.startswith("vorpal.modules") for n in names), relative
