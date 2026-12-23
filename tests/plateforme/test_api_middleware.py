"""Brique D1 : identifiant de requête, en-têtes de sécurité, CORS strict, réglages."""

from __future__ import annotations

import pytest
from fastapi import APIRouter, Response
from fastapi.testclient import TestClient
from httpx import Response as HttpResponse

from tests.plateforme.api_helpers import HEX32, assert_problem, make_client
from vorpal.core.errors import ValidationError
from vorpal.plateforme.api.app import create_app
from vorpal.plateforme.api.context import current_request_id, request_id_var
from vorpal.plateforme.api.middleware import (
    CONTENT_SECURITY_POLICY,
    ProblemCORSMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    UnhandledErrorMiddleware,
)
from vorpal.plateforme.settings import DEFAULT_HSTS_MAX_AGE, ApiSettings, parse_origins

ORIGIN = "https://app.vorpal.cd"


def routes_client(settings: ApiSettings | None = None) -> TestClient:
    router = APIRouter()

    @router.get("/rid")
    def rid() -> dict[str, str]:
        return {"request_id": current_request_id()}

    @router.get("/boom")
    def boom() -> None:
        raise RuntimeError("interne")

    @router.get("/cached")
    def cached(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "private, max-age=60"
        return {"ok": "oui"}

    @router.post("/items")
    def items() -> dict[str, str]:
        return {"ok": "oui"}

    @router.get("/invalid")
    def invalid() -> None:
        raise ValidationError("Non.")

    return make_client(router, settings=settings)


# -- identifiant de requête ----------------------------------------------------------------------
def test_request_id_is_generated_per_request() -> None:
    client = routes_client()
    first, second = client.get("/healthz"), client.get("/healthz")
    assert HEX32.fullmatch(first.headers["x-request-id"])
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


def test_valid_incoming_request_id_is_kept() -> None:
    response = routes_client().get("/api/v1/rid", headers={"X-Request-ID": "front-2026.12-ab_cd"})
    assert response.headers["x-request-id"] == "front-2026.12-ab_cd"
    assert response.json() == {"request_id": "front-2026.12-ab_cd"}  # visible des routes et journaux


@pytest.mark.parametrize(
    "incoming", ["court", "a" * 65, "avec espace 12345", "bad;id=12345678", "é" * 10, "-leading-dash"]
)
def test_unsafe_incoming_request_id_is_replaced(incoming: str) -> None:
    # En octets : httpx refuse d'envoyer un en-tête non ASCII sous forme de texte.
    response = routes_client().get("/healthz", headers={"X-Request-ID": incoming.encode("latin-1")})
    assert HEX32.fullmatch(response.headers["x-request-id"])


def test_request_id_is_on_every_kind_of_response_and_matches_the_problem_body() -> None:
    client = routes_client()
    for response in (
        client.get("/healthz"),
        client.get("/api/v1/inexistant"),
        client.get("/api/v1/invalid"),
        client.get("/api/v1/boom"),
        client.post("/api/v1/items", content=b"x", headers={"content-type": "text/plain"}),
        client.get("/api/v1/openapi.json"),
    ):
        assert HEX32.fullmatch(response.headers["x-request-id"])
        if response.status_code >= 400:
            assert response.json()["request_id"] == response.headers["x-request-id"]


def test_request_id_context_is_reset_after_the_request() -> None:
    assert request_id_var.get() is None
    routes_client().get("/api/v1/rid")
    assert request_id_var.get() is None
    assert HEX32.fullmatch(current_request_id())  # hors requête : un identifiant neuf, pas d'erreur


# -- en-têtes de sécurité -----------------------------------------------------------------------
def assert_secure(headers: dict[str, str], *, hsts: bool = True) -> None:
    assert headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "default-src 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"
    if hsts:
        assert headers["strict-transport-security"] == f"max-age={DEFAULT_HSTS_MAX_AGE}"
    else:
        assert "strict-transport-security" not in headers


def test_security_headers_on_success_and_on_every_error() -> None:
    client = routes_client()
    for response in (
        client.get("/healthz"),
        client.get("/api/v1/rid"),
        client.get("/api/v1/inexistant"),  # 404
        client.post("/healthz"),  # 405
        client.get("/api/v1/invalid"),  # 422 du domaine
        client.get("/api/v1/boom"),  # 500 non géré : l'intergiciel d'erreur est à l'intérieur
        client.get("/api/v1/openapi.json"),
    ):
        assert_secure(dict(response.headers))


def test_hsts_can_be_disabled() -> None:
    client = routes_client(ApiSettings(hsts_max_age=0))
    assert_secure(dict(client.get("/healthz").headers), hsts=False)


def test_a_route_can_set_its_own_cache_control_without_losing_the_other_headers() -> None:
    response = routes_client().get("/api/v1/cached")
    assert response.headers["cache-control"] == "private, max-age=60"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers.get_list("cache-control") == ["private, max-age=60"]  # pas de doublon


def test_middleware_stack_order() -> None:
    from vorpal.plateforme.observability.middleware import ObservabilityMiddleware

    app = create_app(ApiSettings(cors_origins=(ORIGIN,)))
    assert [m.cls for m in app.user_middleware] == [
        RequestIdMiddleware,
        ObservabilityMiddleware,  # G5
        SecurityHeadersMiddleware,
        ProblemCORSMiddleware,
        UnhandledErrorMiddleware,
    ]
    without_cors = create_app(ApiSettings())
    assert ProblemCORSMiddleware not in [m.cls for m in without_cors.user_middleware]


# -- CORS --------------------------------------------------------------------------------------------
def cors_client() -> TestClient:
    return routes_client(ApiSettings(cors_origins=(ORIGIN,)))


def test_allowed_origin_gets_credentialed_cors_headers() -> None:
    response = cors_client().get("/healthz", headers={"Origin": ORIGIN})
    assert response.headers["access-control-allow-origin"] == ORIGIN  # jamais « * »
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "Origin" in response.headers["vary"]
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed and "etag" in exposed and "retry-after" in exposed


def test_unknown_or_absent_origin_gets_no_cors_headers() -> None:
    client = cors_client()
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "http://app.vorpal.cd"}, {}):
        response = client.get("/healthz", headers=headers)
        # Sans Allow-Origin le navigateur refuse la lecture (Starlette ajoute tout de même
        # Allow-Credentials pour une origine inconnue : sans effet).
        assert "access-control-allow-origin" not in response.headers
    assert "access-control-allow-credentials" not in client.get("/healthz").headers


def test_cors_headers_are_also_on_unhandled_errors() -> None:
    """Sinon le navigateur n'afficherait qu'une erreur réseau opaque au lieu du problème."""
    response = cors_client().get("/api/v1/boom", headers={"Origin": ORIGIN})
    assert_problem(response, 500, "internal_error")
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert_secure(dict(response.headers))


def preflight(client: TestClient, **overrides: str) -> HttpResponse:
    headers = {
        "Origin": ORIGIN,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type, x-csrf-token, idempotency-key, if-match",
    }
    headers.update(overrides)
    return client.options("/api/v1/items", headers=headers)


def test_preflight_allowed() -> None:
    response = preflight(cors_client())
    assert response.status_code == 200
    headers = response.headers
    assert headers["access-control-allow-origin"] == ORIGIN
    assert headers["access-control-allow-credentials"] == "true"
    assert "POST" in headers["access-control-allow-methods"]
    assert headers["access-control-max-age"] == "600"
    assert HEX32.fullmatch(headers["x-request-id"])
    assert_secure(dict(headers))


@pytest.mark.parametrize(
    "override",
    [
        {"Origin": "https://evil.example"},
        {"Access-Control-Request-Method": "TRACE"},
        {"Access-Control-Request-Headers": "x-evil"},
        {"Access-Control-Request-Headers": "content-type, authorization"},
    ],
)
def test_refused_preflight_is_a_problem(override: dict[str, str]) -> None:
    response = preflight(cors_client(), **override)
    assert_problem(response, 400, "cors_forbidden")
    assert_secure(dict(response.headers))
    if "Origin" in override:  # origine inconnue : jamais de Allow-Origin
        assert "access-control-allow-origin" not in response.headers


def test_without_configured_origins_cors_is_off() -> None:
    response = preflight(routes_client())
    assert_problem(response, 405, "method_not_allowed")
    assert "access-control-allow-origin" not in response.headers


# -- réglages -------------------------------------------------------------------------------------------
def test_origins_are_normalised() -> None:
    assert parse_origins(" HTTPS://App.Vorpal.cd , https://app.vorpal.cd,http://localhost:5173,,") == (
        "https://app.vorpal.cd",
        "http://localhost:5173",
    )
    assert parse_origins("") == ()


@pytest.mark.parametrize(
    "bad",
    ["*", "null", "https://*.vorpal.cd", "https://app.vorpal.cd/", "https://app.vorpal.cd/x",
     "ftp://app.vorpal.cd", "app.vorpal.cd", "https://user@app.vorpal.cd", "https://app.vorpal.cd?x=1",
     "https://", "https://app.vorpal.cd:abc"],
)  # fmt: skip
def test_invalid_origins_are_refused(bad: str) -> None:
    with pytest.raises(ValidationError) as caught:
        parse_origins(bad)
    assert caught.value.code == "invalid_setting"
    with pytest.raises(ValidationError):
        ApiSettings(cors_origins=(bad,))  # une construction à la main ne contourne pas la liste blanche


def test_settings_from_environ() -> None:
    env = {
        "VORPAL_CORS_ORIGINS": f"{ORIGIN}, http://localhost:5173",
        "VORPAL_HSTS_MAX_AGE": "600",
        "VORPAL_READINESS_TIMEOUT": "0.5",
    }
    settings = ApiSettings.from_environ(env)
    assert settings == ApiSettings((ORIGIN, "http://localhost:5173"), 600, 0.5)
    assert ApiSettings.from_environ({}) == ApiSettings()
    assert ApiSettings().cors_origins == () and ApiSettings().hsts_max_age == 31_536_000


@pytest.mark.parametrize(
    "env",
    [
        {"VORPAL_HSTS_MAX_AGE": "-1"},
        {"VORPAL_HSTS_MAX_AGE": "beaucoup"},
        {"VORPAL_READINESS_TIMEOUT": "0"},
        {"VORPAL_READINESS_TIMEOUT": "nan"},
        {"VORPAL_READINESS_TIMEOUT": "vite"},
        {"VORPAL_CORS_ORIGINS": "*"},
    ],
)
def test_invalid_environment_is_refused(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError) as caught:
        ApiSettings.from_environ(env)
    assert caught.value.code == "invalid_setting"


def test_create_app_reads_the_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VORPAL_CORS_ORIGINS", ORIGIN)
    monkeypatch.setenv("VORPAL_HSTS_MAX_AGE", "0")
    app = create_app()
    assert app.state.settings == ApiSettings((ORIGIN,), 0)
