"""Gardes de routes et table des routes (brique D2).

Chaque dépendance de garde (``require_session``, ``require_company``, ``require_permission``, voir
``deps.py``) porte une marque (``GuardSpec``). Ce module relit la table des routes d'une application
FastAPI et en déduit, SANS rien appeler :

- les routes sans garde (hors liste blanche explicite ``PUBLIC_ROUTES``) ;
- les permissions exigées qui ne sont déclarées nulle part ;
- les routes liées à une entreprise (celles de la matrice d'isolation) ;
- les entrées périmées de la liste blanche.

``assert_routes_guarded`` est appelé à la composition de l'application (``create_secured_app``) : une
route sans garde empêche le démarrage. Le test d'isolation s'appuie sur ``tenant_routes``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from fastapi import FastAPI
from fastapi.routing import APIRoute

from vorpal.core.errors import VorpalError

GUARD_ATTR = "__vorpal_guard__"
GuardKind = Literal["session", "company", "permission"]

# Seules routes accessibles sans session (sondes d'exploitation, schéma publié, connexion).
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/metrics"),  # G5 : protégé par son propre jeton, 404 sans configuration
        ("GET", "/api/v1/openapi.json"),
        ("POST", "/api/v1/auth/login"),
    }
)

_F = TypeVar("_F")
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})
_PATH_PARAM = re.compile(r"\{([^}:]+)(?::[^}]*)?\}")


class RouteGuardError(VorpalError):
    """La table des routes ne respecte pas la règle « aucune route sans garde »."""


@dataclass(frozen=True)
class GuardSpec:
    kind: GuardKind
    permission: str | None = None

    @property
    def tenant_scoped(self) -> bool:
        """La garde ouvre le contexte d'une entreprise (appartenance vérifiée)."""
        return self.kind in ("company", "permission")


@dataclass(frozen=True)
class RouteInfo:
    method: str
    path: str
    guards: tuple[GuardSpec, ...]

    @property
    def key(self) -> tuple[str, str]:
        return (self.method, self.path)

    @property
    def label(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def tenant_scoped(self) -> bool:
        return any(g.tenant_scoped for g in self.guards)

    @property
    def permissions(self) -> tuple[str, ...]:
        return tuple(g.permission for g in self.guards if g.permission is not None)

    @property
    def path_params(self) -> tuple[str, ...]:
        return tuple(_PATH_PARAM.findall(self.path))


def mark_guard(func: _F, spec: GuardSpec) -> _F:
    """Pose la marque de garde sur une dépendance et la renvoie."""
    setattr(func, GUARD_ATTR, spec)
    return func


def guard_of(call: object) -> GuardSpec | None:
    value = getattr(call, GUARD_ATTR, None)
    return value if isinstance(value, GuardSpec) else None


def _collect(dependant: Any, found: list[GuardSpec]) -> None:
    for sub in getattr(dependant, "dependencies", ()):
        spec = guard_of(getattr(sub, "call", None))
        if spec is not None:
            found.append(spec)
        _collect(sub, found)


REGISTRY_ATTR = "guarded_routers"


def register_router(app: FastAPI, router: Any, prefix: str) -> None:
    """Déclare un routeur inclus dans l'application et son préfixe.

    Depuis FastAPI 0.16x, ``app.routes`` ne contient plus les routes d'un routeur inclus mais une
    enveloppe (``_IncludedRouter``) : l'audit relit donc les routeurs eux-mêmes, avec les préfixes
    déclarés ici (``create_secured_app`` le fait pour chaque routeur). Un routeur inclus sans avoir
    été déclaré est signalé comme route sans garde.
    """
    registry: list[tuple[Any, str]] = getattr(app.state, REGISTRY_ATTR, None) or []
    registry.append((router, prefix))
    setattr(app.state, REGISTRY_ATTR, registry)


def _registry(app: FastAPI) -> list[tuple[Any, str]]:
    # Les routeurs de l'API d'exploitation (sondes) sont connus de D1 : publics par construction.
    from vorpal.plateforme.api import health
    from vorpal.plateforme.observability import metrics

    return [(health.router, ""), (metrics.router, ""), *(getattr(app.state, REGISTRY_ATTR, None) or [])]


def _rows_of_route(route: Any, prefix: str) -> list[RouteInfo]:
    path = getattr(route, "path", None)
    if not isinstance(path, str):
        return [RouteInfo("*", f"{prefix}<{type(route).__name__}>", ())]
    full = prefix + path
    methods = getattr(route, "methods", None)
    if not methods:  # sous-application montée, WebSocket... : jamais auditée
        return [RouteInfo("*", full, ())]
    guards: list[GuardSpec] = []
    if isinstance(route, APIRoute):
        _collect(route.dependant, guards)
    return [RouteInfo(m, full, tuple(guards)) for m in sorted(set(methods) - _IGNORED_METHODS)]


def _flatten(routes: Iterable[Any], prefix: str, known: dict[int, str]) -> list[RouteInfo]:
    rows: list[RouteInfo] = []
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:  # enveloppe d'un routeur inclus (FastAPI >= 0.16x)
            if prefix == "" and id(inner) in known:
                rows.extend(_flatten(inner.routes, known[id(inner)], known))
            elif prefix != "" or id(inner) in known:  # inclusion imbriquée
                nested = getattr(getattr(route, "include_context", None), "prefix", "") or ""
                rows.extend(_flatten(inner.routes, prefix + str(nested), known))
            else:
                rows.append(RouteInfo("*", "<routeur inclus hors audit>", ()))
        else:
            rows.extend(_rows_of_route(route, prefix))
    return rows


def route_table(app: FastAPI) -> list[RouteInfo]:
    """Une ligne par (méthode, chemin), gardes comprises. Tout ce qui ne peut pas être interprété
    (sous-application montée, WebSocket, routeur non déclaré) apparaît avec la méthode ``*`` et sans
    garde : il est donc signalé par ``audit_routes``."""
    known = {id(router): prefix for router, prefix in _registry(app)}
    return _flatten(app.routes, "", known)


def tenant_routes(app: FastAPI) -> list[RouteInfo]:
    """Routes liées à une entreprise : celles que la matrice d'isolation doit couvrir."""
    return [r for r in route_table(app) if r.tenant_scoped]


def audit_routes(
    app: FastAPI,
    known_permissions: Iterable[str],
    public: frozenset[tuple[str, str]] = PUBLIC_ROUTES,
) -> list[str]:
    """Liste des anomalies (vide si tout est en règle)."""
    known = frozenset(known_permissions)
    problems: list[str] = []
    table = route_table(app)
    present = {r.key for r in table}
    for row in table:
        if not row.guards and row.key not in public:
            problems.append(f"route sans garde : {row.label}")
        for permission in row.permissions:
            if permission not in known:
                problems.append(f"permission inconnue « {permission} » : {row.label}")
    for method, path in sorted(public - present):
        problems.append(f"entrée publique sans route : {method} {path}")
    return problems


def assert_routes_guarded(
    app: FastAPI,
    known_permissions: Iterable[str],
    public: frozenset[tuple[str, str]] = PUBLIC_ROUTES,
) -> None:
    problems = audit_routes(app, known_permissions, public)
    if problems:
        raise RouteGuardError("Table des routes invalide : " + " ; ".join(problems))
