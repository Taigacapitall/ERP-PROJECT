"""Brique D1 : /healthz, /readyz, arrêt propre. La base de contrôle tourne sur SQLite ET PostgreSQL."""

from __future__ import annotations

import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from tests.plateforme.api_helpers import assert_problem, make_client
from vorpal.plateforme.api.app import create_app
from vorpal.plateforme.api.health import (
    ReadinessCheck,
    ReadinessProbe,
    control_database_check,
    head_revision,
)
from vorpal.plateforme.control import migrate
from vorpal.plateforme.settings import ApiSettings


def ok() -> None:
    return None


def failing() -> None:
    raise RuntimeError("password=hunter2 host=db.interne:5432")


# -- /healthz -----------------------------------------------------------------------------------
def test_healthz_is_minimal_and_needs_nothing() -> None:
    response = make_client(readiness=[ReadinessCheck("db", failing)]).get("/healthz")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
    assert response.headers["content-type"] == "application/json"


def test_probes_are_at_the_root_not_under_the_api_prefix() -> None:
    client = make_client()
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert_problem(client.get("/api/v1/healthz"), 404, "not_found")
    assert_problem(client.get("/api/v1/readyz"), 404, "not_found")


# -- /readyz ------------------------------------------------------------------------------------
def test_readyz_without_checks_is_ready() -> None:
    response = make_client().get("/readyz")
    assert response.status_code == 200 and response.json() == {"status": "ready", "checks": {}}


def test_readyz_reports_each_check_in_declared_order() -> None:
    client = make_client(readiness=[ReadinessCheck("b", ok), ReadinessCheck("a", ok)])
    assert list(client.get("/readyz").json()["checks"].items()) == [("b", "ok"), ("a", "ok")]


def test_failing_check_is_a_503_problem_that_never_leaks_the_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = make_client(readiness=[ReadinessCheck("db", failing), ReadinessCheck("cache", ok)])
    with caplog.at_level(logging.WARNING, logger="vorpal.plateforme.api"):
        response = client.get("/readyz")
    body = assert_problem(response, 503, "not_ready")
    assert body["checks"] == {"db": "failed", "cache": "ok"}
    assert "hunter2" not in response.text and "db.interne" not in response.text
    assert any(r.exc_info and "hunter2" in str(r.exc_info[1]) for r in caplog.records)  # au journal


def test_hanging_check_times_out_without_blocking_and_runs_one_at_a_time() -> None:
    release, started = threading.Event(), []

    def hang() -> None:
        started.append(1)
        release.wait(10)

    client = make_client(
        readiness=[ReadinessCheck("db", hang)], settings=ApiSettings(readiness_timeout=0.2)
    )
    try:
        begin = time.monotonic()
        first = client.get("/readyz")
        assert time.monotonic() - begin < 2
        assert assert_problem(first, 503, "not_ready")["checks"] == {"db": "timeout"}
        # Une base qui ne répond plus ne doit pas épuiser les fils : pas de 2e exécution en parallèle.
        second = client.get("/readyz")
        assert assert_problem(second, 503, "not_ready")["checks"] == {"db": "timeout"}
        assert started == [1]
    finally:
        release.set()
    time.sleep(0.1)
    assert client.get("/readyz").status_code == 200  # la base répond de nouveau : prêt
    assert len(started) == 2


def test_probe_refuses_duplicate_names() -> None:
    with pytest.raises(ValueError, match="uniques"):
        ReadinessProbe([ReadinessCheck("x", ok), ReadinessCheck("x", ok)], 1.0)


# -- arrêt ----------------------------------------------------------------------------------------
def test_shutdown_hooks_run_in_order_after_readiness_flips(caplog: pytest.LogCaptureFixture) -> None:
    calls: list[str] = []

    def first() -> None:
        calls.append(f"first(shutting_down={app.state.shutting_down})")

    def broken() -> None:
        calls.append("broken")
        raise RuntimeError("échec de fermeture")

    def last() -> None:
        calls.append("last")

    app = create_app(ApiSettings(), shutdown_hooks=[first, broken, last])
    with caplog.at_level(logging.ERROR, logger="vorpal.plateforme.api"):
        with TestClient(app) as client:
            assert client.get("/readyz").status_code == 200
            assert calls == []  # rien avant l'arrêt
        # Une fermeture en échec n'empêche pas les suivantes ; l'erreur est journalisée.
        assert calls == ["first(shutting_down=True)", "broken", "last"]
    assert app.state.shutting_down is True
    assert any("fonction de fermeture" in r.getMessage() for r in caplog.records)


def test_readyz_is_503_while_shutting_down() -> None:
    app = create_app(ApiSettings())
    client = TestClient(app)
    app.state.shutting_down = True
    response = client.get("/readyz")
    assert assert_problem(response, 503, "shutting_down")["checks"] == {}
    assert client.get("/healthz").status_code == 200  # vivant tant que le processus tourne


# -- base de contrôle réelle ---------------------------------------------------------------------
def test_head_revision_is_the_latest_migration(migrated: Engine) -> None:
    assert migrate.current_revision(migrated) == head_revision()


def test_control_database_check_ready(migrated: Engine) -> None:
    client = make_client(readiness=[control_database_check(migrated)])
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"control_database": "ok"}}


def test_control_database_check_refuses_an_unmigrated_database(engine: Engine) -> None:
    client = make_client(readiness=[control_database_check(engine)])
    assert assert_problem(client.get("/readyz"), 503, "not_ready")["checks"] == {
        "control_database": "failed"
    }


def test_control_database_check_refuses_an_outdated_schema(migrated: Engine) -> None:
    client = make_client(readiness=[control_database_check(migrated)])
    assert client.get("/readyz").status_code == 200
    migrate.downgrade(migrated, "-1")
    assert assert_problem(client.get("/readyz"), 503, "not_ready")["checks"] == {
        "control_database": "failed"
    }
    migrate.upgrade(migrated)
    assert client.get("/readyz").status_code == 200  # revenu à jour : prêt sans redémarrage


def test_control_database_check_survives_a_disposed_engine(migrated: Engine) -> None:
    check = control_database_check(migrated)
    migrated.dispose()
    check.run()  # le moteur se reconnecte tout seul : toujours prêt


def test_unreachable_control_database_is_not_ready() -> None:
    def unreachable() -> None:
        raise ConnectionError("injoignable")

    client = make_client(readiness=[ReadinessCheck("control_database", unreachable)])
    assert assert_problem(client.get("/readyz"), 503, "not_ready")["checks"] == {
        "control_database": "failed"
    }
