"""Brique D1 : format d'erreur uniforme RFC 9457, codes stables, aucune fuite."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

import pytest
from fastapi import APIRouter, HTTPException
from fastapi.testclient import TestClient
from starlette.types import Message

from tests.plateforme.api_helpers import CODE_FORMAT, Item, assert_problem, make_client
from vorpal.core.errors import (
    ComplianceError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    ValidationError,
    VorpalError,
)
from vorpal.plateforme.api.errors import ApiError, snake_case
from vorpal.plateforme.api.middleware import UnhandledErrorMiddleware
from vorpal.plateforme.security.lockout import TooManyAttemptsError
from vorpal.plateforme.security.passwords import AuthenticationError
from vorpal.plateforme.security.totp import InvalidSecondFactorError, SecondFactorRequiredError
from vorpal.plateforme.tenancy.cache import CacheClosedError, CacheSaturatedError
from vorpal.plateforme.tenancy.runtime import TenantUnavailableError


class CustomValidation(ValidationError):
    """Sous-classe sans code propre : le code vient de son nom."""


class OtherDomainError(VorpalError):
    """Erreur du domaine sans correspondance HTTP."""


def raising(exc: BaseException) -> TestClient:
    router = APIRouter()

    @router.get("/err")
    def err() -> None:
        raise exc

    return make_client(router)


# (erreur, statut, code, en-têtes attendus, détail repris tel quel ?)
CASES: list[tuple[Any, int, str, dict[str, str], bool]] = [
    (ValidationError("Champ invalide."), 422, "validation_error", {}, True),
    (ValidationError("Société.", code="invalid_company"), 422, "invalid_company", {}, True),
    (CustomValidation("Autre."), 422, "custom_validation", {}, True),
    (NotFoundError("Entreprise introuvable.", code="company_not_found"), 404, "company_not_found", {}, True),
    (NotFoundError("Introuvable."), 404, "not_found", {}, True),
    (ConflictError("Déjà pris."), 409, "conflict", {}, True),
    (ComplianceError("Règle fiscale."), 422, "compliance_error", {}, True),
    (ExternalServiceError("Panne"), 502, "external_service_error", {}, False),
    (AuthenticationError(), 401, "invalid_credentials", {}, True),
    (SecondFactorRequiredError(), 401, "totp_required", {}, True),
    (InvalidSecondFactorError(), 401, "totp_invalid", {}, True),
    (TooManyAttemptsError(timedelta(seconds=90)), 429, "too_many_attempts", {"retry-after": "90"}, True),
    (TooManyAttemptsError(), 429, "too_many_attempts", {}, True),
    (TenantUnavailableError("Suspendue.", code="company_suspended"), 403, "company_suspended", {}, True),
    (TenantUnavailableError("Archivée.", code="company_archived"), 403, "company_archived", {}, True),
    (TenantUnavailableError("Inactive.", code="company_not_active"), 403, "company_not_active", {}, True),
    (TenantUnavailableError("db 10.0.0.5", code="tenant_unreachable"), 503, "tenant_unreachable", {}, False),
    (TenantUnavailableError("x", code="company_not_provisioned"), 503, "company_not_provisioned", {}, False),
    (CacheSaturatedError("x", code="cache_saturated"), 503, "cache_saturated", {"retry-after": "1"}, False),
    (CacheClosedError("x", code="runtime_closed"), 503, "runtime_closed", {}, False),
    (OtherDomainError("secret interne"), 500, "other_domain_error", {}, False),
]


@pytest.mark.parametrize(("exc", "status", "code", "headers", "verbatim"), CASES)
def test_domain_errors_map_to_stable_problem(
    exc: VorpalError, status: int, code: str, headers: dict[str, str], verbatim: bool
) -> None:
    response = raising(exc).get("/api/v1/err")
    body = assert_problem(response, status, code)
    for name, value in headers.items():
        assert response.headers[name] == value
    if "retry-after" not in headers:
        assert "retry-after" not in response.headers
    if verbatim:
        assert body["detail"] == exc.message  # message français du domaine
    else:  # 5xx : jamais de message interne
        assert body["detail"] != exc.message
        assert "10.0.0.5" not in response.text and "secret interne" not in response.text


def test_api_error_is_explicit_and_keeps_headers_and_extensions() -> None:
    exc = ApiError(
        409, "stale_version", "Modifié ailleurs.", headers={"X-Hint": "reload"}, extra={"current": 3}
    )
    response = raising(exc).get("/api/v1/err")
    body = assert_problem(response, 409, "stale_version")
    assert body["detail"] == "Modifié ailleurs." and body["current"] == 3
    assert response.headers["x-hint"] == "reload"


def test_api_error_extension_cannot_override_standard_members() -> None:
    exc = ApiError(400, "bad_thing", "Non.", extra={"status": 200, "code": "x", "request_id": "x"})
    assert_problem(raising(exc).get("/api/v1/err"), 400, "bad_thing")


@pytest.mark.parametrize(
    "args",
    [(200, "ok", "m"), (700, "ok", "m"), (400, "Mauvais Code", "m"), (400, "", "m"), (400, "9x", "m")],
)
def test_api_error_refuses_bad_arguments(args: tuple[int, str, str]) -> None:
    with pytest.raises(ValueError):
        ApiError(*args)


def test_api_error_5xx_keeps_its_own_message() -> None:
    response = raising(ApiError(503, "maintenance", "Maintenance jusqu'à 18 h.")).get("/api/v1/err")
    assert assert_problem(response, 503, "maintenance")["detail"] == "Maintenance jusqu'à 18 h."


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("ValidationError", "validation_error"),
        ("PasswordPolicyError", "password_policy_error"),
        ("HTTPServerError", "http_server_error"),
        ("Déjà-Vu 2", "d_j_vu_2"),
        ("123", "error"),
    ],
)
def test_snake_case(name: str, expected: str) -> None:
    assert snake_case(name) == expected
    assert CODE_FORMAT.fullmatch(snake_case(name))


def test_non_snake_domain_code_is_normalised() -> None:
    response = raising(ValidationError("x", code="Mon Code!")).get("/api/v1/err")
    assert_problem(response, 422, "mon_code")


# -- erreurs HTTP du framework --------------------------------------------------------------------
def test_unknown_route_is_a_problem() -> None:
    response = make_client().get("/api/v1/inexistant")
    body = assert_problem(response, 404, "not_found")
    assert body["detail"] == "Ressource introuvable."  # français, pas « Not Found »
    assert body["title"] == "Not Found"


def test_method_not_allowed_keeps_allow_header() -> None:
    response = make_client().post("/healthz")
    assert_problem(response, 405, "method_not_allowed")
    assert "GET" in response.headers["allow"]


def test_http_exception_detail_and_headers() -> None:
    router = APIRouter()

    @router.get("/teapot")
    def teapot() -> None:
        raise HTTPException(418, detail="Je suis une théière.", headers={"X-Tea": "1"})

    @router.get("/denied")
    def denied() -> None:
        raise HTTPException(401, headers={"WWW-Authenticate": "Session"})

    @router.get("/leaky")
    def leaky() -> None:
        raise HTTPException(503, detail="base db.interne:5432 injoignable")

    client = make_client(router)
    teapot_response = client.get("/api/v1/teapot")
    body = assert_problem(teapot_response, 418, "http_418")
    assert body["detail"] == "Je suis une théière." and teapot_response.headers["x-tea"] == "1"
    denied_response = client.get("/api/v1/denied")
    assert_problem(denied_response, 401, "unauthorized")
    assert denied_response.headers["www-authenticate"] == "Session"
    leaky_response = client.get("/api/v1/leaky")
    assert_problem(leaky_response, 503, "service_unavailable")
    assert "db.interne" not in leaky_response.text


# -- validation de la requête ----------------------------------------------------------------------
def validation_client() -> TestClient:
    router = APIRouter()

    @router.post("/items")
    def create_item(item: Item) -> dict[str, str]:
        return {"name": item.name}

    @router.get("/limit")
    def limit(limit: int) -> dict[str, int]:
        return {"limit": limit}

    return make_client(router)


def test_validation_error_lists_pointers_without_echoing_values() -> None:
    response = validation_client().post(
        "/api/v1/items", json={"name": "a", "password": "mot-de-passe-secret"[:5]}
    )
    body = assert_problem(response, 422, "validation_error")
    errors: list[dict[str, str]] = body["errors"]
    assert [e["pointer"] for e in errors] == ["/body/password"]
    assert errors[0]["code"] == "string_too_short" and errors[0]["message"]
    assert set(errors[0]) == {"pointer", "code", "message"}  # ni « input », ni « ctx », ni « url »
    assert "mot-" not in response.text  # la valeur reçue ne revient jamais


def test_validation_error_for_missing_fields_and_query() -> None:
    client = validation_client()
    missing = assert_problem(client.post("/api/v1/items", json={}), 422, "validation_error")
    pointers = {e["pointer"] for e in missing["errors"]}
    assert pointers == {"/body/name", "/body/password"}
    query = assert_problem(client.get("/api/v1/limit", params={"limit": "zzsentinelzz"}), 422, "validation_error")
    assert query["errors"][0]["pointer"] == "/query/limit"
    assert "zzsentinelzz" not in client.get("/api/v1/limit", params={"limit": "zzsentinelzz"}).text


def test_invalid_json_body_is_a_problem() -> None:
    response = validation_client().post(
        "/api/v1/items", content=b'{"name": "a", ', headers={"content-type": "application/json"}
    )
    body = assert_problem(response, 422, "validation_error")
    assert body["errors"][0]["code"] == "json_invalid"


# -- erreurs non gérées ------------------------------------------------------------------------------
def test_unhandled_exception_is_a_500_without_internal_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    router = APIRouter()

    @router.get("/boom")
    def boom() -> None:
        raise RuntimeError("password=hunter2 host=db.interne /etc/secret")

    # raise_server_exceptions=True : même ainsi, rien ne remonte au client de test.
    client = make_client(router, raise_server_exceptions=True)
    with caplog.at_level(logging.ERROR, logger="vorpal.plateforme.api"):
        response = client.get("/api/v1/boom")
    body = assert_problem(response, 500, "internal_error")
    assert body["detail"] == "Une erreur interne est survenue."
    assert "hunter2" not in response.text and "db.interne" not in response.text
    # Le détail est dans le journal, retrouvable par l'identifiant de requête.
    logged = [r for r in caplog.records if r.exc_info]
    assert logged and body["request_id"] in logged[0].getMessage()
    assert logged[0].exc_info is not None and "hunter2" in str(logged[0].exc_info[1])


def test_response_model_violation_is_a_500_not_a_leak() -> None:
    router = APIRouter()

    @router.get("/bad", response_model=Item)
    def bad() -> Any:
        return {"name": "x"}  # password manquant : défaut de l'API, pas du client

    assert_problem(make_client(router).get("/api/v1/bad"), 500, "internal_error")


def test_domain_error_without_http_mapping_is_logged_as_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR, logger="vorpal.plateforme.api"):
        raising(OtherDomainError("x")).get("/api/v1/err")
    assert any("sans statut HTTP" in r.getMessage() for r in caplog.records)


def test_exception_after_response_started_is_not_swallowed() -> None:
    sent: list[Message] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("après le début de la réponse")

    async def receive() -> Message:
        return {"type": "http.request"}

    async def send(message: Message) -> None:
        sent.append(message)

    with pytest.raises(RuntimeError, match="après le début"):
        asyncio.run(UnhandledErrorMiddleware(app)({"type": "http"}, receive, send))
    assert [m["type"] for m in sent] == ["http.response.start"]  # pas de second début de réponse


def test_non_http_scopes_pass_through() -> None:
    seen: list[str] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["type"])

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(message: Message) -> None:
        raise AssertionError(message)

    asyncio.run(UnhandledErrorMiddleware(app)({"type": "lifespan"}, receive, send))
    assert seen == ["lifespan"]
