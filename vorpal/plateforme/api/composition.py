"""Composition de l'application protégée (brique D2).

``create_secured_app`` branche D1 (``create_app``) sur D2 : routeur d'authentification, services
(``app.state.services``), sonde ``/readyz`` de la base de contrôle, fermetures (runtime puis base de
contrôle), et surtout la vérification « aucune route sans garde » : une route non déclarée publique ou
une permission inconnue empêche l'application de démarrer.

Les routeurs des modules (D5, chargés seulement si le module est actif, R2) se passent par ``routers``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from fastapi import APIRouter, FastAPI

from vorpal.plateforme.api import changes
from vorpal.plateforme.api.app import API_PREFIX, create_app
from vorpal.plateforme.api.deps import ApiServices
from vorpal.plateforme.api.guards import assert_routes_guarded, register_router
from vorpal.plateforme.api.health import ReadinessCheck, control_database_check
from vorpal.plateforme.api.routes import auth
from vorpal.plateforme.settings import ApiSettings


def create_secured_app(
    services: ApiServices,
    settings: ApiSettings | None = None,
    *,
    routers: Sequence[APIRouter] = (),
    readiness: Sequence[ReadinessCheck] = (),
    shutdown_hooks: Sequence[Callable[[], None]] = (),
) -> FastAPI:
    all_routers = [auth.router, changes.router, *routers]
    app = create_app(
        settings,
        readiness=[control_database_check(services.control_engine), *readiness],
        routers=all_routers,
        shutdown_hooks=[*shutdown_hooks, *services.shutdown_hooks()],
    )
    app.state.services = services
    for router in all_routers:  # préfixe imposé par create_app : l'audit relit ces routeurs
        register_router(app, router, API_PREFIX)
    assert_routes_guarded(app, services.known)
    return app
