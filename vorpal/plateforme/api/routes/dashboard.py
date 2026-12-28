"""Tableau de bord (brique F3, ADR-050) : ``GET /api/v1/dashboard``.

- Entreprise de la SESSION (R5) ; droits contrôlés à CHAQUE requête, avant le cache.
- Lit seulement les agrégats (F1, F2), jamais les tables des modules.
- Cache court en mémoire (``CACHE_SECONDS``), une entrée par entreprise, période et jour.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import date
from functools import cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_company
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.schemas.dashboard import DashboardOut, PeriodCode
from vorpal.plateforme.api.schemas.declare import contract
from vorpal.plateforme.dashboard.aggregates import PROJECTOR_NAME
from vorpal.plateforme.dashboard.contract import Projector, default_projectors, reference_day
from vorpal.plateforme.dashboard.summary import period_start, read_sales
from vorpal.plateforme.navigation import view_permission
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.rbac import is_allowed

router = APIRouter(prefix="/dashboard", tags=["Tableau de bord"])

COMPANY = require_company()
CACHE_SECONDS = 15.0
_CACHE_ENTRIES = 512


class ShortCache:
    """Cache borné à durée courte. Deux calculs simultanés d'une même clé sont sans conséquence."""

    def __init__(self, ttl: float = CACHE_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str, date], tuple[float, dict[str, Any]]] = {}

    def get(self, key: tuple[str, str, date], build: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            found = self._entries.get(key)
        if found is not None and now - found[0] < self._ttl:
            return found[1]
        value = build()
        with self._lock:
            if len(self._entries) >= _CACHE_ENTRIES:
                self._entries.clear()
            self._entries[key] = (now, value)
        return value


@cache
def _projector() -> Projector | None:
    return default_projectors().get(PROJECTOR_NAME)


def _cache(request: Request) -> ShortCache:
    found = getattr(request.app.state, "dashboard_cache", None)
    if not isinstance(found, ShortCache):
        found = request.app.state.dashboard_cache = ShortCache()
    return found


def _sales(access: Access, period: str, today: date) -> dict[str, Any]:
    projector = _projector()
    running = access.tenant.module_states.get(PROJECTOR_NAME) == "RUNNING"
    if projector is None or not running:
        return {
            "etat": "non_disponible", "mis_a_jour_le": None, "a_jour": False,
            "incomplet": False, "en_erreur": False, "devises": [],
        }
    status, currencies = read_sales(access.tenant.engine, projector, period, today)
    return {
        "etat": status.state,
        "mis_a_jour_le": None if status.updated_at is None else iso_utc(as_utc(status.updated_at)),
        "a_jour": status.up_to_date,
        "incomplet": status.rejected,
        "en_erreur": status.failed,
        "devises": currencies,
    }


@router.get(
    "",
    summary="Tableau de bord de l'entreprise de la session",
    description=(
        "Indicateurs de vente par devise, sans conversion. `etat` distingue des chiffres disponibles, "
        "un calcul en cours et une source absente. `ventes` vaut `null` sans le droit de consultation."
    ),
    responses=contract(DashboardOut),
)
def get_dashboard(
    request: Request,
    access: Annotated[Access, Depends(COMPANY)],
    services: Annotated[ApiServices, Depends(get_services)],
    period: Annotated[PeriodCode, Query()] = "mois",
) -> JSONResponse:
    today = reference_day(services.sessions.clock())
    entry = next((e for e in services.entries if e.name == PROJECTOR_NAME), None)
    permission = None if entry is None else view_permission(entry)
    sales: dict[str, Any] | None = None
    if permission is not None and is_allowed(services.authz, access.user, permission):
        sales = _cache(request).get(
            (access.tenant.entreprise_id, period, today), lambda: _sales(access, period, today)
        )
    return JSONResponse(
        {
            "entreprise": access.tenant.slug,
            "periode": {
                "code": period,
                "du": period_start(period, today).isoformat(),
                "au": today.isoformat(),
            },
            "ventes": sales,
        }
    )
