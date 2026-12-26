"""Composition exécutable de l'API protégée (brique E2).

``create_app_from_environ`` est la fabrique à donner à uvicorn :

    uvicorn --factory vorpal.plateforme.api.bootstrap:create_app_from_environ

Elle construit une seule fois les ressources partagées (base de contrôle, ``TenantRuntime``, hacheur de mots
de passe, sessions, TOTP) à partir de l'ENVIRONNEMENT, puis délègue à ``create_secured_app`` (D2), qui refuse
de démarrer si une route n'est pas gardée. Rien ne s'ouvre à l'import ; les moteurs SQLAlchemy sont
paresseux : une base injoignable rend ``/readyz`` non prêt, elle n'empêche pas le démarrage.

Variables d'environnement :

- ``VORPAL_CONTROL_DATABASE_URL`` : base de contrôle (obligatoire, même nom que les scripts D7) ;
- ``VORPAL_ADMIN_DATABASE_URL`` : compte d'administration PostgreSQL des bases d'entreprise (obligatoire) ;
- ``VORPAL_MASTER_KEY`` / ``VORPAL_MASTER_KEY_PREVIOUS`` ou ``VORPAL_MASTER_KEY_FILE`` : clés maîtres (B2).
  AUCUNE valeur par défaut : sans clé, l'application refuse de démarrer ;
- réglages déjà définis ailleurs : ``ApiSettings.from_environ`` (CORS, HSTS) et
  ``RuntimeSettings.from_environ`` (pool des entreprises).

Les messages d'erreur citent le NOM d'une variable, jamais sa valeur.
"""

from __future__ import annotations

import importlib
import logging
import os
import pkgutil
from collections.abc import Mapping
from types import ModuleType

from fastapi import APIRouter, FastAPI
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api import modules, routes
from vorpal.plateforme.api.composition import create_secured_app
from vorpal.plateforme.api.deps import ApiServices
from vorpal.plateforme.api.pagination import derive_cursor_key
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.jobs import projection_trigger
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.observability.logging import configure_logging
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, SecretError
from vorpal.plateforme.security.totp import TotpService
from vorpal.plateforme.settings import ApiSettings
from vorpal.plateforme.tenancy.runtime import RuntimeSettings, TenantRuntime
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

CONTROL_URL_VARIABLE = "VORPAL_CONTROL_DATABASE_URL"
ADMIN_URL_VARIABLE = "VORPAL_ADMIN_DATABASE_URL"

# ``create_secured_app`` monte déjà ces routeurs : les redécouvrir les dupliquerait.
_MOUNTED_BY_COMPOSITION = frozenset({"auth"})

_log = logging.getLogger("vorpal.plateforme.api")


class BootstrapError(VorpalError):
    """Configuration absente ou invalide : l'application ne peut pas démarrer."""


def normalize_database_url(url: str) -> str:
    """``postgresql://`` devient ``postgresql+psycopg://`` (le pilote installé ; psycopg2 ne l'est pas)."""
    parsed = make_url(url)
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")
    return parsed.render_as_string(hide_password=False)


def require_setting(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise BootstrapError(f"{name} est absente.", code="missing_setting")
    return value


def _package_routers(package: ModuleType) -> list[APIRouter]:
    found: list[APIRouter] = []
    for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda item: item.name):
        if info.name in _MOUNTED_BY_COMPOSITION:
            continue
        router = getattr(importlib.import_module(f"{package.__name__}.{info.name}"), "router", None)
        if isinstance(router, APIRouter):
            found.append(router)
    return found


def discover_routers() -> list[APIRouter]:
    """Routeurs de la Plateforme (``api/routes``) et des modules (``api/modules``), hors ceux de la composition.

    Une route ajoutée plus tard est montée sans modification ici ; si elle n'est pas gardée,
    ``create_secured_app`` empêche le démarrage (échec fermé).
    """
    return [*_package_routers(routes), *_package_routers(modules)]


def _control_engine(env: Mapping[str, str]) -> Engine:
    return create_engine(normalize_database_url(require_setting(env, CONTROL_URL_VARIABLE)), pool_pre_ping=True)


def build_services(env: Mapping[str, str]) -> ApiServices:
    """Construit les ressources partagées. Lève ``BootstrapError`` si la configuration est incomplète."""
    try:
        keyring = KeyRing.from_environment(env)
    except SecretError as exc:  # le message ne contient jamais de valeur de clé
        raise BootstrapError(f"Clé maître inutilisable : {exc.message}", code="invalid_master_key") from exc
    admin_url = require_setting(env, ADMIN_URL_VARIABLE)
    control = _control_engine(env)
    box = SecretBox(keyring)
    entries = load_catalog()
    runtime = TenantRuntime(
        control,
        PostgresDedicatedStrategy(admin_url),
        box,
        entries,
        settings=RuntimeSettings.from_environ(env),
        bus_listeners=(projection_trigger(TaskQueue(control)),) if len(default_projectors()) else (),
    )
    return ApiServices.create(
        control_engine=control,
        runtime=runtime,
        hasher=PasswordService(),
        entries=entries,
        totp=TotpService(box),
        cursor_key=derive_cursor_key(keyring),
    )


def create_app_from_environ(env: Mapping[str, str] | None = None) -> FastAPI:
    """Application protégée complète, configurée par l'environnement (``os.environ`` par défaut)."""
    source: Mapping[str, str] = os.environ if env is None else env
    configure_logging(source)
    services = build_services(source)
    app = create_secured_app(
        services, ApiSettings.from_environ(source), routers=discover_routers()
    )
    _log.info("API protégée composée (%d routes).", len(app.routes))
    return app


__all__ = [
    "ADMIN_URL_VARIABLE",
    "CONTROL_URL_VARIABLE",
    "BootstrapError",
    "build_services",
    "create_app_from_environ",
    "discover_routers",
    "normalize_database_url",
    "require_setting",
]
