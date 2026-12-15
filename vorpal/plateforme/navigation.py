"""Navigation affichable pour une session (brique E3, ADR-025).

Calcul PUR (aucune base, aucune requête) : à partir du catalogue, des modules qui TOURNENT pour l'entreprise
de la session et du droit de l'utilisateur, il rend les entrées de menu à montrer. Il ne duplique aucune règle du
catalogue : maturité, archivage et dépendances restent décidés par ``catalog.navigation`` (C1) ; ce module y
ajoute seulement le filtre par droit.

Règle du droit de consultation (échec fermé) : un module n'apparaît que si l'utilisateur détient SA permission de
consultation, lue dans l'entrée du catalogue : l'unique permission déclarée qui se termine par ``.view``.
L'identifiant d'un module n'est PAS le préfixe de ses permissions (``comptabilite`` déclare ``compta.view``) :
on ne la déduit jamais du nom. Un module sans permission ``.view``, ou avec plusieurs (ambiguïté), n'est pas affiché.

Le module n'importe aucun module métier (règle R2, vérifiée par ``tests/plateforme/test_architecture.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from vorpal.core.module import BaseModule
from vorpal.plateforme import catalog
from vorpal.plateforme.catalog import CatalogEntry, LoadResult, Maturity

VIEW_SUFFIX = ".view"


@dataclass(frozen=True)
class NavigationItem:
    route: str
    labels: dict[str, str]


@dataclass(frozen=True)
class NavigationModule:
    id: str
    labels: dict[str, str]
    maturity: Maturity
    items: tuple[NavigationItem, ...]


def view_permission(entry: CatalogEntry) -> str | None:
    """Permission de consultation déclarée par le module, ou ``None`` si elle est absente ou ambiguë."""
    views = [p for p in entry.permissions if p.endswith(VIEW_SUFFIX)]
    return views[0] if len(views) == 1 else None


def visible_navigation(
    entries: list[CatalogEntry],
    running: Mapping[str, type[BaseModule]],
    allows: Callable[[str], bool],
    min_maturity: Maturity = "beta",
) -> list[NavigationModule]:
    """Modules et entrées à afficher, dans l'ordre du catalogue.

    ``running`` : les modules qui tournent pour l'entreprise de la session (état ``RUNNING``), nom -> classe.
    ``allows`` : la permission est-elle détenue par l'utilisateur de la session ?
    """
    by_name = {entry.name: entry for entry in entries}
    links = catalog.navigation(
        entries,
        LoadResult(loaded=dict(running)),
        enabled=set(running),
        min_maturity=min_maturity,
    )
    allowed: dict[str, bool] = {}

    def may_see(module: str) -> bool:
        if module not in allowed:
            permission = view_permission(by_name[module])
            allowed[module] = permission is not None and allows(permission)
        return allowed[module]

    grouped: dict[str, list[NavigationItem]] = {}
    for link in links:
        if may_see(link.module):
            grouped.setdefault(link.module, []).append(
                NavigationItem(link.route, dict(link.labels))
            )
    return [
        NavigationModule(
            id=name,
            labels=dict(by_name[name].labels),
            maturity=by_name[name].maturity,
            items=tuple(items),
        )
        for name, items in grouped.items()
    ]
