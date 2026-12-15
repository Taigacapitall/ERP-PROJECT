"""Navigation de l'application (brique E3, ADR-025) : ce que la session peut afficher dans son menu.

``GET /api/v1/navigation`` rend les modules (et leurs entrées) réellement DISPONIBLES pour l'entreprise de la
session : module démarré pour cette entreprise, assez mûr, dépendances satisfaites, et dont l'utilisateur détient
la permission de consultation (``navigation.visible_navigation``). Le front applique ce résultat : il ne calcule
ni maturité, ni activation, ni droit (R4).

L'entreprise vient de la SESSION (R5) : aucun paramètre ne la désigne. Aucun cache : la réponse dépend de
l'entreprise ET de l'utilisateur, et le catalogue est en mémoire.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from vorpal.core.module import BaseModule
from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_company
from vorpal.plateforme.catalog import Maturity
from vorpal.plateforme.navigation import NavigationItem, NavigationModule, visible_navigation
from vorpal.plateforme.security.rbac import is_allowed

router = APIRouter(prefix="/navigation", tags=["Navigation"])

COMPANY = require_company()
_RUNNING = "RUNNING"


class LabelsOut(BaseModel):
    """Libellé de donnée du catalogue, dans chaque langue de l'application."""

    fr: str
    en: str


class NavigationItemOut(BaseModel):
    route: str
    label: LabelsOut


class NavigationModuleOut(BaseModel):
    id: str
    label: LabelsOut
    maturity: Maturity
    items: list[NavigationItemOut]


class NavigationOut(BaseModel):
    entreprise: str  # slug de l'entreprise SERVIE : le client écarte une réponse qui n'est pas celle de sa session
    modules: list[NavigationModuleOut]


def _labels(raw: dict[str, str]) -> LabelsOut:
    return LabelsOut(fr=raw["fr"], en=raw["en"])  # le catalogue garantit les deux langues (C1)


def _item_out(item: NavigationItem) -> NavigationItemOut:
    return NavigationItemOut(route=item.route, label=_labels(item.labels))


def _module_out(module: NavigationModule) -> NavigationModuleOut:
    return NavigationModuleOut(
        id=module.id,
        label=_labels(module.labels),
        maturity=module.maturity,
        items=[_item_out(item) for item in module.items],
    )


@router.get(
    "",
    summary="Navigation disponible pour la session",
    description=(
        "Modules et entrées de menu que l'utilisateur peut afficher dans l'entreprise de la session. "
        "Un module n'apparaît que s'il tourne pour cette entreprise et si l'utilisateur détient sa "
        "permission de consultation (`<domaine>.view` déclarée par le catalogue). Liste vide possible. "
        "`entreprise` est le slug de l'entreprise servie (celle de la session)."
    ),
)
def navigation_route(
    access: Annotated[Access, Depends(COMPANY)],
    services: Annotated[ApiServices, Depends(get_services)],
) -> NavigationOut:
    tenant = access.tenant
    running: dict[str, type[BaseModule]] = {
        name: type(module)
        for name, module in tenant.modules.items()
        if tenant.module_states.get(name) == _RUNNING
    }
    modules = visible_navigation(
        list(services.entries),
        running,
        lambda permission: is_allowed(services.authz, access.user, permission),
    )
    return NavigationOut(
        entreprise=tenant.slug, modules=[_module_out(module) for module in modules]
    )
