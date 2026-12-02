"""Intergiciels de l'API (brique D1) : identifiant de requête, en-têtes de sécurité, CORS strict,
capture des erreurs non gérées.

Ce sont des intergiciels ASGI purs (pas de ``BaseHTTPMiddleware`` : il casse la propagation du
contexte et le flux des réponses). Ordre, du plus externe au plus interne :

    RequestIdMiddleware -> SecurityHeadersMiddleware -> CORS -> UnhandledErrorMiddleware -> routes

La capture des erreurs non gérées est volontairement à l'INTÉRIEUR des autres : Starlette traite une
exception ``Exception`` dans son intergiciel le plus externe, donc la réponse 500 produite là
n'aurait ni identifiant de requête ni en-têtes de sécurité ni en-têtes CORS.
"""

from __future__ import annotations

import logging
import re

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vorpal.plateforme.api.context import new_request_id, request_id_var
from vorpal.plateforme.api.errors import internal_error_response, problem_response

_log = logging.getLogger("vorpal.plateforme.api")

REQUEST_ID_HEADER = "X-Request-ID"
# Un identifiant fourni par le client n'est repris que s'il est sûr à écrire dans les journaux et les
# en-têtes (pas d'espace, de saut de ligne ni de caractère de contrôle) ; sinon on en génère un.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,63}$")

# API pure : aucune ressource n'a à être chargée ni encadrée (frame-ancestors), aucun formulaire.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)

CORS_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
CORS_REQUEST_HEADERS = (
    "Accept",
    "Accept-Language",
    "Content-Type",
    "Idempotency-Key",
    "If-Match",
    "X-CSRF-Token",
    REQUEST_ID_HEADER,
)
CORS_EXPOSED_HEADERS = (REQUEST_ID_HEADER, "ETag", "Location", "Retry-After")
CORS_MAX_AGE = 600


def _incoming_request_id(scope: Scope) -> str:
    raw_headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
    for name, value in raw_headers:
        if name == b"x-request-id":
            candidate = value.decode("latin-1")
            if _VALID_REQUEST_ID.fullmatch(candidate):
                return candidate
            break
    return new_request_id()


class RequestIdMiddleware:
    """Un identifiant par requête : dans le contexte (journaux, erreurs), ``scope["state"]`` et la
    réponse (en-tête ``X-Request-ID``), y compris pour les erreurs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _incoming_request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        token = request_id_var.set(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id_var.reset(token)


class SecurityHeadersMiddleware:
    """CSP stricte, HSTS, nosniff, anti-cadrage, pas de Referer, pas de cache (§5.2).

    Une route peut poser elle-même l'un de ces en-têtes (par exemple un ``Cache-Control`` pour une
    ressource à ETag) : une valeur déjà présente n'est jamais écrasée.
    """

    def __init__(self, app: ASGIApp, *, hsts_max_age: int) -> None:
        self.app = app
        self._headers: list[tuple[str, str]] = [
            ("Content-Security-Policy", CONTENT_SECURITY_POLICY),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Cache-Control", "no-store"),
        ]
        if hsts_max_age > 0:
            # Sans includeSubDomains : le domaine de l'API peut partager sa racine avec un site
            # qui n'est pas (encore) en HTTPS. Ignoré par les navigateurs sur une connexion HTTP.
            self._headers.append(("Strict-Transport-Security", f"max-age={hsts_max_age}"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self._headers:
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class ProblemCORSMiddleware(CORSMiddleware):
    """CORS de Starlette, dont le refus de préflight est une erreur RFC 9457 (et non du texte brut)."""

    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code == 200:
            return response
        kept = {
            name: value
            for name, value in response.headers.items()
            if name.startswith("access-control-") or name == "vary"
        }
        return problem_response(
            400,
            "cors_forbidden",
            "Origine, méthode ou en-têtes refusés par la politique CORS.",
            headers=kept,
        )


class UnhandledErrorMiddleware:
    """Toute exception non gérée devient un 500 RFC 9457 sans détail interne (le détail va au journal)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            _log.exception(
                "Erreur non gérée (request_id=%s).", scope.get("state", {}).get("request_id")
            )
            if started:  # réponse déjà commencée : on ne peut plus la remplacer
                raise
            await internal_error_response()(scope, receive, send)
