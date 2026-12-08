"""Erreurs de l'API au format RFC 9457 (``application/problem+json``), brique D1.

Toute réponse d'erreur de l'API a la même forme, quelle qu'en soit l'origine (erreur du domaine,
route inconnue, validation de la requête, erreur interne, refus CORS) :

    {"type": "urn:vorpal:problem:<code>", "title": "Not Found", "status": 404,
     "detail": "Entreprise introuvable.", "instance": "urn:vorpal:request:<id>",
     "code": "company_not_found", "request_id": "<id>"}

- ``code`` est STABLE : c'est lui que le front traduit (§5.10) ; ``detail`` est un message français
  destiné à être lu, ``title`` la formule HTTP standard.
- Un code déjà en minuscules et soulignés (``company_suspended``) est repris tel quel ; le code par
  défaut d'une ``VorpalError`` (le nom de sa classe) est converti (``PasswordPolicyError`` devient
  ``password_policy_error``), sauf pour les cinq erreurs de base du Core (``validation_error``,
  ``conflict``, ``not_found``, ``compliance_error``, ``external_service_error``).
- Aucune erreur 5xx ne divulgue de message interne : le ``detail`` est générique, le détail est dans
  les journaux, retrouvable par ``request_id``.
- La validation de la requête n'écho jamais la valeur reçue (un mot de passe mal formé ne doit pas
  revenir dans la réponse) : seuls l'emplacement (pointeur JSON), le type d'erreur et son message
  sont donnés.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from vorpal.core.errors import (
    ComplianceError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    ValidationError,
    VorpalError,
)
from vorpal.plateforme.api.context import current_request_id
from vorpal.plateforme.control.team import TeamForbiddenError
from vorpal.plateforme.control.users import UserNotFoundError
from vorpal.plateforme.security.lockout import TooManyAttemptsError
from vorpal.plateforme.security.passwords import AuthenticationError
from vorpal.plateforme.security.totp import InvalidSecondFactorError, SecondFactorRequiredError
from vorpal.plateforme.tenancy.cache import CacheClosedError, CacheSaturatedError
from vorpal.plateforme.tenancy.runtime import TenantUnavailableError

_log = logging.getLogger("vorpal.plateforme.api")

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_TYPE_PREFIX = "urn:vorpal:problem:"
PROBLEM_INSTANCE_PREFIX = "urn:vorpal:request:"
MAX_FIELD_ERRORS = 50

_CODE = re.compile(r"^[a-z][a-z0-9_]*$")


# -- Schémas (documentation OpenAPI ; les réponses réelles sont construites par problem_body) ------
class FieldError(BaseModel):
    pointer: str
    code: str
    message: str


class Problem(BaseModel):
    """Corps de toute réponse d'erreur (RFC 9457) ; ``errors`` n'existe que pour une validation."""

    type: str
    title: str
    status: int
    detail: str
    instance: str
    code: str
    request_id: str
    errors: list[FieldError] | None = None


class ReadinessProblem(Problem):
    """Réponse 503 de ``/readyz`` : l'état de chaque vérification (jamais le texte des erreurs)."""

    checks: dict[str, str]


_STATUS_DESCRIPTIONS = {
    401: "Authentification requise ou identifiants invalides.",
    403: "Accès refusé (permission manquante, entreprise suspendue...).",
    404: "Ressource introuvable.",
    422: "Données invalides (le champ ``errors`` donne l'emplacement de chaque erreur).",
    429: "Trop de requêtes ou de tentatives (voir l'en-tête Retry-After).",
    500: "Erreur interne (le détail est dans les journaux, retrouvable par request_id).",
    503: "Service temporairement indisponible.",
}

# Réponses d'erreur communes, ajoutées à chaque routeur monté par create_app. Le type de contenu
# application/problem+json est posé à la génération du schéma (voir api/openapi.py).
PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": Problem, "description": text} for status, text in _STATUS_DESCRIPTIONS.items()
}


# -- Erreur levée par les routes -----------------------------------------------------------------
class ApiError(VorpalError):
    """Erreur HTTP explicite d'une route ou d'une dépendance (D2 : ``ApiError(401, "session_required", ...)``).

    Le message est destiné à l'utilisateur : il est repris tel quel même pour un 5xx.
    """

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: Mapping[str, str] | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        if not 400 <= status <= 599:
            raise ValueError("Une erreur d'API a un statut HTTP 4xx ou 5xx.")
        if not _CODE.fullmatch(code):
            raise ValueError("Le code d'erreur est en minuscules et soulignés (ex. session_required).")
        super().__init__(message, code=code)
        self.status = status
        self.headers = dict(headers or {})
        self.extra = dict(extra or {})


# -- Construction de la réponse -----------------------------------------------------------------
@dataclass(frozen=True)
class ProblemSpec:
    status: int
    code: str
    detail: str
    headers: Mapping[str, str] = field(default_factory=dict)
    extra: Mapping[str, Any] = field(default_factory=dict)


def snake_case(name: str) -> str:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()
    cleaned = re.sub(r"[^a-z0-9_]+", "_", spaced).strip("_")
    return cleaned if _CODE.fullmatch(cleaned) else "error"


_DEFAULT_DETAIL = {
    400: "Requête invalide.",
    401: "Authentification requise.",
    403: "Accès refusé.",
    404: "Ressource introuvable.",
    405: "Méthode non autorisée.",
    406: "Format de réponse non disponible.",
    409: "Conflit avec l'état actuel de la ressource.",
    413: "Requête trop volumineuse.",
    415: "Type de contenu non pris en charge.",
    422: "Les données envoyées sont invalides.",
    429: "Trop de requêtes. Réessayez plus tard.",
    500: "Une erreur interne est survenue.",
    502: "Un service externe a échoué.",
    503: "Service temporairement indisponible.",
}
_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "unprocessable_content",
    429: "too_many_requests",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
}


def default_detail(status: int) -> str:
    return _DEFAULT_DETAIL.get(status, "Erreur.")


def problem_title(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def problem_body(
    *,
    status: int,
    code: str,
    detail: str,
    request_id: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    rid = request_id or current_request_id()
    body: dict[str, Any] = {
        "type": PROBLEM_TYPE_PREFIX + code,
        "title": problem_title(status),
        "status": status,
        "detail": detail,
        "instance": PROBLEM_INSTANCE_PREFIX + rid,
        "code": code,
        "request_id": rid,
    }
    for key, value in (extra or {}).items():
        body.setdefault(key, value)  # une extension ne remplace jamais un membre standard
    return body


def problem_response(
    status: int,
    code: str,
    detail: str | None = None,
    *,
    headers: Mapping[str, str] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        problem_body(status=status, code=code, detail=detail or default_detail(status), extra=extra),
        status_code=status,
        headers=dict(headers or {}),
        media_type=PROBLEM_MEDIA_TYPE,
    )


def internal_error_response() -> JSONResponse:
    return problem_response(500, "internal_error")


# -- Correspondance erreur du domaine -> statut HTTP --------------------------------------------
# Premier élément qui correspond (isinstance) ; la dernière colonne est le code par défaut des erreurs
# de base du Core (dont le code est le nom de la classe). Les sous-classes gardent leur code propre.
_RULES: tuple[tuple[type[VorpalError], int, str | None], ...] = (
    (TooManyAttemptsError, 429, None),
    (AuthenticationError, 401, None),
    (SecondFactorRequiredError, 401, None),
    (InvalidSecondFactorError, 401, None),
    (CacheSaturatedError, 503, None),
    (CacheClosedError, 503, None),
    (TenantUnavailableError, 503, None),
    (UserNotFoundError, 404, None),
    (TeamForbiddenError, 403, None),  # D6 : role_forbidden
    (NotFoundError, 404, "not_found"),
    (ConflictError, 409, "conflict"),
    (ValidationError, 422, "validation_error"),
    (ComplianceError, 422, "compliance_error"),
    (ExternalServiceError, 502, "external_service_error"),
)
# D3 : statut propre à un code stable (le module émet « version_conflict », la Plateforme en fait un 412).
_STATUS_BY_CODE = {"version_conflict": 412}
# Entreprise connue mais qui ne peut pas être servie : refus (403) ; panne d'infrastructure : 503.
_TENANT_REFUSED = frozenset({"company_suspended", "company_archived", "company_not_active"})


def spec_for_exception(exc: VorpalError) -> ProblemSpec:
    """Statut, code stable, message et en-têtes d'une erreur du domaine."""
    if isinstance(exc, ApiError):
        return ProblemSpec(exc.status, exc.code, exc.message, exc.headers, exc.extra)
    for exc_type, status, default in _RULES:
        if not isinstance(exc, exc_type):
            continue
        # Le code par défaut ne vaut que pour la classe de base elle-même, pas pour ses sous-classes.
        code = exc.code
        if code == type(exc).__name__:
            code = default if default and type(exc) is exc_type else snake_case(code)
        elif not _CODE.fullmatch(code):
            code = snake_case(code)
        headers: dict[str, str] = {}
        extra: dict[str, Any] = {}
        status = _STATUS_BY_CODE.get(code, status)
        current_version = getattr(exc, "current_version", None)
        if code == "version_conflict" and isinstance(current_version, int) and current_version >= 1:
            headers["ETag"] = f'"v{current_version}"'
            extra["current_version"] = current_version
        if isinstance(exc, TooManyAttemptsError) and exc.retry_after_seconds is not None:
            headers["Retry-After"] = str(exc.retry_after_seconds)
        if isinstance(exc, CacheSaturatedError):
            headers["Retry-After"] = "1"
        if isinstance(exc, TenantUnavailableError) and code in _TENANT_REFUSED:
            status = 403
        detail = default_detail(status) if status >= 500 else exc.message
        return ProblemSpec(status, code, detail, headers, extra)
    # Erreur du domaine sans correspondance : un défaut de programmation, pas une faute du client.
    _log.error("Erreur du domaine sans statut HTTP : %s", type(exc).__name__, exc_info=exc)
    code = exc.code if _CODE.fullmatch(exc.code) else snake_case(exc.code)
    return ProblemSpec(500, code, default_detail(500))


def _pointer(location: tuple[Any, ...]) -> str:
    parts = (str(p).replace("~", "~0").replace("/", "~1") for p in location)
    return "/" + "/".join(parts)


def _validation_problem(exc: RequestValidationError) -> JSONResponse:
    errors = [
        # Ni la valeur reçue (« input ») ni le contexte : voir la docstring du module.
        {"pointer": _pointer(tuple(e["loc"])), "code": str(e["type"]), "message": str(e["msg"])}
        for e in exc.errors()[:MAX_FIELD_ERRORS]
    ]
    return problem_response(422, "validation_error", extra={"errors": errors})


def _http_problem(exc: StarletteHTTPException) -> JSONResponse:
    status = exc.status_code
    code = _HTTP_CODES.get(status, f"http_{status}")
    # Les en-têtes imposés par Starlette (Allow sur un 405, WWW-Authenticate...) sont conservés.
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail != problem_title(status) else None
    if status >= 500 or detail is None:
        detail = default_detail(status)
    return problem_response(status, code, detail, headers=exc.headers)


async def _handle_exception(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, RequestValidationError):
        return _validation_problem(exc)
    if isinstance(exc, StarletteHTTPException):
        return _http_problem(exc)
    if isinstance(exc, VorpalError):
        spec = spec_for_exception(exc)
        return problem_response(
            spec.status, spec.code, spec.detail, headers=spec.headers, extra=spec.extra
        )
    _log.error("Exception inattendue dans un gestionnaire d'erreurs.", exc_info=exc)
    return internal_error_response()


def install_error_handlers(app: FastAPI) -> None:
    """Enregistre les gestionnaires (les erreurs 500 non gérées sont traitées par l'intergiciel)."""
    for exc_type in (RequestValidationError, StarletteHTTPException, VorpalError):
        app.add_exception_handler(exc_type, _handle_exception)
