"""Composition exécutable de l'API protégée (E2) : démarrage, refus sans clé, aucun secret journalisé."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    BootstrapError,
    build_services,
    create_app_from_environ,
    discover_routers,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.api.deps import ApiServices
from vorpal.plateforme.control import migrate
from vorpal.plateforme.security.secrets import generate_master_key

ADMIN_URL = "postgresql://admin:motdepasse-admin@127.0.0.1:5432/vorpal_e2e"  # jamais ouvert dans ces tests


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    control = tmp_path / "control.db"
    engine = create_engine(f"sqlite:///{control}")
    migrate.upgrade(engine)
    engine.dispose()
    return {
        CONTROL_URL_VARIABLE: f"sqlite:///{control}",
        ADMIN_URL_VARIABLE: ADMIN_URL,
        "VORPAL_MASTER_KEY": generate_master_key("test"),
    }


def test_starts_and_serves_the_real_auth_routes(env: dict[str, str]) -> None:
    app = create_app_from_environ(env)
    assert isinstance(app.state.services, ApiServices)
    paths = set(app.openapi()["paths"])
    assert {"/healthz", "/api/v1/auth/login", "/api/v1/auth/me", "/api/v1/users", "/api/v1/company"} <= paths
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 200  # la base de contrôle répond
        response = client.post(
            "/api/v1/auth/login", json={"email": "inconnu@exemple.cd", "password": "x" * 12}
        )
        assert response.status_code == 401
        assert response.json()["code"] == "invalid_credentials"
        assert client.get("/api/v1/auth/me").json()["code"] == "session_required"


def test_refuses_to_start_without_a_master_key(env: dict[str, str]) -> None:
    del env["VORPAL_MASTER_KEY"]
    with pytest.raises(BootstrapError) as raised:
        create_app_from_environ(env)
    assert raised.value.code == "invalid_master_key"
    assert "VORPAL_MASTER_KEY" in raised.value.message


def test_refuses_a_malformed_master_key_without_echoing_it(env: dict[str, str]) -> None:
    env["VORPAL_MASTER_KEY"] = "ma-cle-secrete-mal-formee"
    with pytest.raises(BootstrapError) as raised:
        build_services(env)
    assert "ma-cle-secrete" not in raised.value.message


@pytest.mark.parametrize("name", [CONTROL_URL_VARIABLE, ADMIN_URL_VARIABLE])
def test_refuses_a_missing_database_setting(env: dict[str, str], name: str) -> None:
    del env[name]
    with pytest.raises(BootstrapError) as raised:
        build_services(env)
    assert raised.value.code == "missing_setting"
    assert name in raised.value.message


def test_never_logs_a_secret(env: dict[str, str], caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        create_app_from_environ(env)
    key_material = env["VORPAL_MASTER_KEY"].split(":", 1)[1]
    assert key_material not in caplog.text
    assert "motdepasse-admin" not in caplog.text


def test_nothing_is_read_from_the_environment_at_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VORPAL_MASTER_KEY", raising=False)
    monkeypatch.delenv(CONTROL_URL_VARIABLE, raising=False)
    with pytest.raises(BootstrapError):
        create_app_from_environ()  # c'est l'appel qui lit l'environnement, pas l'import du module


def test_postgres_urls_use_the_installed_driver() -> None:
    assert normalize_database_url("postgresql://u:p@h:5432/d").startswith("postgresql+psycopg://u:p@h:5432/d")
    assert normalize_database_url("postgresql+psycopg://u:p@h/d") == "postgresql+psycopg://u:p@h/d"
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_require_setting_rejects_blank_values() -> None:
    with pytest.raises(BootstrapError):
        require_setting({"A": "   "}, "A")
    assert require_setting({"A": " v "}, "A") == "v"


def test_discovery_mounts_each_router_once_and_not_the_composed_ones() -> None:
    routers = discover_routers()
    assert len({id(router) for router in routers}) == len(routers)
    prefixes = {route.path for router in routers for route in router.routes}  # type: ignore[attr-defined]
    assert any(path.startswith("/users") for path in prefixes)
    assert any(path.startswith("/customers") for path in prefixes)  # module Ventes
    assert not any(path.startswith("/auth") for path in prefixes)
