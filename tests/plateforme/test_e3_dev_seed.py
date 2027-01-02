"""Données de développement d'E3 : entreprise sans Ventes et comptes de la coquille (ajouts, rien d'existant modifié)."""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

# Fixtures et assistants d'E2 (importés pour pytest : mêmes données, même base jetable).
from tests.plateforme.test_e2_dev_seed import (  # noqa: F401
    box,
    client,
    dev_seed,
    seeded,
    sign_in,
    strategy,
)
from vorpal.plateforme.api.composition import create_secured_app
from vorpal.plateforme.api.routes import navigation
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.settings import ApiSettings

NAVIGATION = "/api/v1/navigation"


@pytest.fixture
def nav_app(seeded: tuple[Engine, FastAPI, dict]) -> FastAPI:  # noqa: F811
    _control, app, _credentials = seeded
    return create_secured_app(app.state.services, ApiSettings(), routers=[navigation.router])


def navigation_of(app: FastAPI, credentials: dict, key: str, **extra: Any) -> dict[str, Any]:
    info = credentials["users"][key]
    browser = client(app)
    response = browser.post(
        "/api/v1/auth/login", json={"email": info["email"], "password": info["password"], **extra}
    )
    assert response.status_code == 200, response.text
    result = browser.get(NAVIGATION)
    assert result.status_code == 200, result.text
    return result.json()  # type: ignore[no-any-return]


def test_the_third_company_has_no_ventes_and_the_others_keep_all_modules(
    seeded: tuple[Engine, FastAPI, dict],  # noqa: F811
    dev_seed: ModuleType,  # noqa: F811
) -> None:
    control, _app, credentials = seeded
    assert credentials["companies"]["gamma"] == "Gamma Négoce"
    with Session(control) as db:
        modules = {row.slug: set(row.modules_actifs) for row in db.scalars(select(Entreprise))}
    assert modules["gamma"] == {"stock"}
    assert {"ventes", "stock"} <= modules["acme"] and {"ventes", "stock"} <= modules["beta"]


def test_the_existing_accounts_and_companies_are_unchanged(
    dev_seed: ModuleType,  # noqa: F811
) -> None:
    by_key = {user.key: user.memberships for user in dev_seed.USERS}
    assert by_key["admin"] == (("acme", "administrateur"),)
    assert by_key["multi"] == (("acme", "lecteur"), ("beta", "administrateur"))
    assert [c.slug for c in dev_seed.COMPANIES][:2] == ["acme", "beta"]
    assert all(c.modules is None for c in dev_seed.COMPANIES[:2])


def test_each_new_account_has_its_own_key_and_a_known_company_and_role(
    dev_seed: ModuleType,  # noqa: F811
) -> None:
    keys = [user.key for user in dev_seed.USERS]
    assert len(set(keys)) == len(keys)
    slugs = {c.slug for c in dev_seed.COMPANIES}
    for user in dev_seed.USERS:
        for slug, role in user.memberships:
            assert slug in slugs
            assert role in {
                "proprietaire",
                "administrateur",
                "comptable",
                "vendeur",
                "acheteur",
                "magasinier",
                "lecteur",
            }
    assert sum(1 for key in keys if key.startswith("coq-")) >= 10


def test_every_shell_account_can_sign_in_and_reaches_the_expected_company(
    seeded: tuple[Engine, FastAPI, dict],  # noqa: F811
    dev_seed: ModuleType,  # noqa: F811
) -> None:
    _control, app, credentials = seeded
    for user in dev_seed.USERS:
        if not user.key.startswith("coq-"):
            continue
        body = sign_in(app, credentials, user.key).json()  # type: ignore[attr-defined]
        if len(user.memberships) == 1:
            assert body["entreprise"]["slug"] == user.memberships[0][0], user.key
        else:
            assert body["entreprise"] is None, user.key  # plusieurs entreprises : le client choisit
        assert not body["must_change_password"] and not body["must_enroll_2fa"], user.key


def test_the_real_navigation_differs_by_company_and_by_role(
    nav_app: FastAPI,
    seeded: tuple[Engine, FastAPI, dict],  # noqa: F811
) -> None:
    _control, _app, credentials = seeded
    with_ventes = navigation_of(nav_app, credentials, "coq-api-ventes")
    # I2, I3, I4 : Stock, Comptabilité et DGI, actifs pour acme, ont des écrans.
    assert [m["id"] for m in with_ventes["modules"]] == ["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"]
    assert len(with_ventes["modules"][0]["items"]) == 6
    for key, company, expected in (
        ("coq-api-sans-ventes", "gamma", ["stock"]),
        ("coq-api-acheteur", "acme", ["achats", "stock"]),  # I1 : l'acheteur voit les Achats
    ):
        body = navigation_of(nav_app, credentials, key)
        assert body["entreprise"] == company
        assert [m["id"] for m in body["modules"]] == expected
        assert all(len(m["items"]) == 4 for m in body["modules"])


def test_the_switch_account_sees_ventes_in_acme_and_only_stock_in_gamma(
    nav_app: FastAPI,
    seeded: tuple[Engine, FastAPI, dict],  # noqa: F811
) -> None:
    _control, _app, credentials = seeded
    assert [
        m["id"]
        for m in navigation_of(nav_app, credentials, "coq-bascule", entreprise="acme")["modules"]
    ] == ["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"]
    gamma = navigation_of(nav_app, credentials, "coq-bascule", entreprise="gamma")
    assert [m["id"] for m in gamma["modules"]] == ["stock"]


def test_running_the_script_again_keeps_the_three_companies_and_their_modules(
    seeded: tuple[Engine, FastAPI, dict],  # noqa: F811
    dev_seed: ModuleType,  # noqa: F811
    strategy: Any,  # noqa: F811
    box: Any,  # noqa: F811
    hasher: Any,
) -> None:
    control, _app, _credentials = seeded
    dev_seed.seed(control, strategy, box, hasher)
    with Session(control) as db:
        modules = {row.slug: set(row.modules_actifs) for row in db.scalars(select(Entreprise))}
    assert set(modules) == {"acme", "beta", "gamma"} and modules["gamma"] == {"stock"}
