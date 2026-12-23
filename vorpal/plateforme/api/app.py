"""Application FastAPI de la Plateforme (brique D1) : ``create_app``.

``create_app`` assemble l'application ; elle ne construit AUCUNE ressource (base de contrôle,
``TenantRuntime``, catalogue...) : la composition de ces ressources se fait à la racine de
l'application (démarrage du serveur, P6) et se passe ici par injection :

- ``readiness`` : vérifications de ``/readyz`` (ex. ``control_database_check(engine)``) ;
- ``routers`` : routeurs montés sous ``/api/v1`` (D2 : authentification ; D5 : routes des modules,
  chargées seulement si le module est actif, R2). Ils reçoivent les réponses d'erreur communes
  (``PROBLEM_RESPONSES``) dans le schéma OpenAPI ;
- ``shutdown_hooks`` : fonctions appelées à l'arrêt, dans l'ordre (ex. ``runtime.close``,
  ``engine.dispose``). Une erreur dans l'une n'empêche pas les suivantes.

Lancement : ``uvicorn --factory vorpal.plateforme.api.app:create_app``.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

import anyio.to_thread
from fastapi import APIRouter, FastAPI

from vorpal.plateforme.api import health
from vorpal.plateforme.api.errors import PROBLEM_RESPONSES, install_error_handlers
from vorpal.plateforme.api.health import ReadinessCheck, ReadinessProbe
from vorpal.plateforme.api.middleware import (
    CORS_EXPOSED_HEADERS,
    CORS_MAX_AGE,
    CORS_METHODS,
    CORS_REQUEST_HEADERS,
    ProblemCORSMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    UnhandledErrorMiddleware,
)
from vorpal.plateforme.observability import metrics as observability_metrics
from vorpal.plateforme.observability.middleware import ObservabilityMiddleware
from vorpal.plateforme.settings import ApiSettings

_log = logging.getLogger("vorpal.plateforme.api")

API_PREFIX = "/api/v1"
OPENAPI_URL = f"{API_PREFIX}/openapi.json"
# Version du contrat d'API (info.version de l'OpenAPI) : « -dev » jusqu'au jalon J1.
API_VERSION = "1.0.0-dev"
API_TITLE = "Vorpal Business Management — API"
API_DESCRIPTION = (
    "API de la Plateforme Vorpal (une seule API pour la PWA et le bureau). Toutes les erreurs sont "
    "au format RFC 9457 (application/problem+json) avec un code stable et un identifiant de "
    "requête (en-tête X-Request-ID)."
)

_PROBLEM_REFS = ("#/components/schemas/Problem", "#/components/schemas/ReadinessProblem")


def _use_problem_media_type(schema: dict[str, Any]) -> None:
    """Les réponses d'erreur sont servies en application/problem+json : le schéma le dit."""
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if not isinstance(operation, dict):
                continue
            for response in operation.get("responses", {}).values():
                content = response.get("content", {})
                body = content.get("application/json")
                if body is not None and body.get("schema", {}).get("$ref") in _PROBLEM_REFS:
                    content["application/problem+json"] = content.pop("application/json")


class VorpalApi(FastAPI):
    def openapi(self) -> dict[str, Any]:
        first = self.openapi_schema is None
        schema = super().openapi()
        if first:
            _use_problem_media_type(schema)
        return schema


def create_app(
    settings: ApiSettings | None = None,
    *,
    readiness: Sequence[ReadinessCheck] = (),
    routers: Sequence[APIRouter] = (),
    shutdown_hooks: Sequence[Callable[[], None]] = (),
) -> FastAPI:
    cfg = settings or ApiSettings.from_environ()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.shutting_down = True  # /readyz passe à 503 : le trafic est détourné
        for hook in shutdown_hooks:
            try:
                await anyio.to_thread.run_sync(hook)
            except Exception:
                _log.exception("Arrêt : une fonction de fermeture a échoué.")

    app = VorpalApi(
        title=API_TITLE,
        version=API_VERSION,
        description=API_DESCRIPTION,
        openapi_url=OPENAPI_URL,
        # Pas d'interface Swagger/ReDoc : elles chargent des scripts externes, incompatibles avec la
        # CSP stricte de l'API (default-src 'none'). Le schéma est publié, le client en est généré.
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.shutting_down = False
    app.state.probe = ReadinessProbe(readiness, cfg.readiness_timeout)

    install_error_handlers(app)
    app.state.metrics = observability_metrics.Metrics(app.state, cfg.disk_path)
    app.include_router(health.router)
    app.include_router(observability_metrics.router)
    for router in routers:
        app.include_router(router, prefix=API_PREFIX, responses=PROBLEM_RESPONSES)

    # Du plus interne au plus externe (add_middleware empile vers l'extérieur) ; voir middleware.py.
    app.add_middleware(UnhandledErrorMiddleware)
    if cfg.cors_origins:
        app.add_middleware(
            ProblemCORSMiddleware,
            allow_origins=list(cfg.cors_origins),
            allow_credentials=True,
            allow_methods=list(CORS_METHODS),
            allow_headers=list(CORS_REQUEST_HEADERS),
            expose_headers=list(CORS_EXPOSED_HEADERS),
            max_age=CORS_MAX_AGE,
        )
    app.add_middleware(SecurityHeadersMiddleware, hsts_max_age=cfg.hsts_max_age)
    app.add_middleware(ObservabilityMiddleware, metrics=app.state.metrics)
    app.add_middleware(RequestIdMiddleware)
    return app
