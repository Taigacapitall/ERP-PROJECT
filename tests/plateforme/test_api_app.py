"""Brique D1 : assemblage (préfixe /api/v1), OpenAPI généré et stable."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi import APIRouter

from tests.plateforme.api_helpers import Item, assert_problem, make_client
from vorpal.plateforme.api.app import API_PREFIX, API_VERSION, OPENAPI_URL, create_app
from vorpal.plateforme.api.errors import Problem, ReadinessProblem
from vorpal.plateforme.settings import ApiSettings

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "export_openapi.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("export_openapi", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sample_router() -> APIRouter:
    router = APIRouter(tags=["Essai"])

    @router.get("/ping")
    def ping() -> dict[str, str]:
        return {"pong": "oui"}

    @router.post("/items")
    def create_item(item: Item) -> dict[str, str]:
        return {"name": item.name}

    return router


def schema_with_router() -> dict[str, Any]:
    return create_app(ApiSettings(), routers=[sample_router()]).openapi()


# -- préfixe -----------------------------------------------------------------------------------------
def test_routers_are_mounted_under_the_api_prefix() -> None:
    client = make_client(sample_router())
    assert API_PREFIX == "/api/v1"
    assert client.get("/api/v1/ping").json() == {"pong": "oui"}
    assert_problem(client.get("/ping"), 404, "not_found")


def test_no_router_means_only_the_probes_and_the_schema() -> None:
    client = make_client()
    assert client.get("/healthz").status_code == 200
    assert client.get(OPENAPI_URL).status_code == 200
    assert_problem(client.get("/api/v1/ping"), 404, "not_found")


# -- OpenAPI -------------------------------------------------------------------------------------------
def test_openapi_is_published_under_the_prefix_only() -> None:
    client = make_client(sample_router())
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200 and response.headers["content-type"] == "application/json"
    assert response.json()["info"]["version"] == API_VERSION
    assert_problem(client.get("/openapi.json"), 404, "not_found")


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/api/v1/docs", "/api/v1/redoc"])
def test_no_swagger_or_redoc_ui(path: str) -> None:
    """Ces interfaces chargent des scripts externes : incompatibles avec la CSP stricte."""
    assert_problem(make_client().get(path), 404, "not_found")


def test_openapi_describes_paths_and_problem_responses() -> None:
    schema = schema_with_router()
    assert set(schema["paths"]) == {"/healthz", "/readyz", "/api/v1/ping", "/api/v1/items"}
    ping = schema["paths"]["/api/v1/ping"]["get"]["responses"]
    # Réponses d'erreur communes aux routeurs montés, servies en application/problem+json.
    for status in ("401", "403", "404", "422", "429", "500", "503"):
        content = ping[status]["content"]
        assert list(content) == ["application/problem+json"]
        assert content["application/problem+json"]["schema"] == {
            "$ref": "#/components/schemas/Problem"
        }
    ready = schema["paths"]["/readyz"]["get"]["responses"]
    assert ready["503"]["content"]["application/problem+json"]["schema"] == {
        "$ref": "#/components/schemas/ReadinessProblem"
    }


def test_openapi_422_is_our_problem_not_the_framework_default() -> None:
    schema = schema_with_router()
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationError" not in schema["components"]["schemas"]
    responses = schema["paths"]["/api/v1/items"]["post"]["responses"]
    assert responses["422"]["content"]["application/problem+json"]["schema"] == {
        "$ref": "#/components/schemas/Problem"
    }


def test_published_problem_schema_matches_the_real_body() -> None:
    schemas = schema_with_router()["components"]["schemas"]
    assert schemas["Problem"]["required"] == [
        "type", "title", "status", "detail", "instance", "code", "request_id",
    ]  # fmt: skip
    assert set(schemas["ReadinessProblem"]["required"]) == set(schemas["Problem"]["required"]) | {
        "checks"
    }
    assert Problem.model_json_schema()["required"] == schemas["Problem"]["required"]
    assert "checks" in ReadinessProblem.model_fields


def test_openapi_is_deterministic() -> None:
    first = json.dumps(schema_with_router(), sort_keys=True)
    second = json.dumps(schema_with_router(), sort_keys=True)
    assert first == second
    app = create_app(ApiSettings(), routers=[sample_router()])
    assert app.openapi() is app.openapi()  # mis en cache, post-traitement appliqué une seule fois


def test_openapi_does_not_depend_on_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = json.dumps(create_app(ApiSettings()).openapi(), sort_keys=True)
    monkeypatch.setenv("VORPAL_CORS_ORIGINS", "https://app.vorpal.cd")
    monkeypatch.setenv("VORPAL_HSTS_MAX_AGE", "0")
    assert json.dumps(create_app().openapi(), sort_keys=True) == baseline


def test_committed_openapi_snapshot_is_up_to_date() -> None:
    """docs/api/openapi.json (source du client TypeScript, E1) : `python scripts/export_openapi.py`."""
    script = load_script()
    assert script.OUTPUT.exists(), "docs/api/openapi.json manquant : python scripts/export_openapi.py"
    assert script.OUTPUT.read_text(encoding="utf-8") == script.render()
    assert script.main(["--check"]) == 0


def test_export_script_check_detects_a_stale_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = load_script()
    stale = tmp_path / "openapi.json"
    monkeypatch.setattr(script, "OUTPUT", stale)
    monkeypatch.setattr(script, "ROOT", tmp_path)
    assert script.main(["--check"]) == 1  # absent
    assert script.main([]) == 0 and stale.read_text(encoding="utf-8") == script.render()
    assert script.main(["--check"]) == 0
    stale.write_text("{}\n", encoding="utf-8")
    assert script.main(["--check"]) == 1
    assert "périmé" in capsys.readouterr().out
