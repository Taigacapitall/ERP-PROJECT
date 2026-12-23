"""Ligne d'accès et mesure de chaque requête HTTP (G5). Intergiciel ASGI pur."""

from __future__ import annotations

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vorpal.plateforme.observability.logging import ACCESS_LOGGER
from vorpal.plateforme.observability.metrics import HTTP_METHODS, Metrics

_access = logging.getLogger(ACCESS_LOGGER)
_log = logging.getLogger("vorpal.observability")

UNMATCHED = "unmatched"
_QUIET = frozenset({"/healthz", "/readyz", "/metrics"})  # sondes : journalisées seulement si elles échouent


def route_template(scope: Scope) -> str:
    """Gabarit complet (préfixe compris). Les FastAPI récents le portent dans le contexte effectif
    de la route incluse, les plus anciens sur la route elle-même."""
    effective = scope.get("fastapi", {}).get("effective_route_context")
    path = getattr(effective, "path", None) or getattr(scope.get("route"), "path", None)
    return path if isinstance(path, str) else UNMATCHED


class ObservabilityMiddleware:
    def __init__(self, app: ASGIApp, *, metrics: Metrics) -> None:
        self.app = app
        self._metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500  # reste 500 si la réponse ne démarre jamais

        async def capture(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            try:
                self._record(scope, status, time.perf_counter() - started)
            except Exception as exc:  # l'observabilité ne fait jamais échouer une requête
                _log.warning("Mesure de requête impossible (%s).", type(exc).__name__)

    def _record(self, scope: Scope, status: int, seconds: float) -> None:
        # Gabarit de route (jamais le chemin réel) ; méthode inconnue et URL inconnue : valeur fixe.
        route = route_template(scope)
        method = scope["method"] if scope["method"] in HTTP_METHODS else "OTHER"
        self._metrics.observe(method, route, status, seconds)
        state = scope.get("state", {})
        level = logging.DEBUG if route in _QUIET and status < 400 else logging.INFO
        _access.log(
            level,
            "requête",
            extra={
                "method": method,
                "route": route,
                "status": status,
                "duration_ms": round(seconds * 1000, 1),
                "entreprise_id": state.get("entreprise_id"),
                "utilisateur_id": state.get("utilisateur_id"),
            },
        )
