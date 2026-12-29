"""Routes du simulateur DGI (brique I4, ADR-056).

Aucun module métier importé (R1) : ``dgi.api`` et le port de lecture de ``ventes.api`` sont appelés par typage
structurel. Droit ET module actif vérifiés sur chaque route. Aucun montant ni donnée fiscale journalisé.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Path, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from vorpal.core.errors import ComplianceError
from vorpal.plateforme.api.deps import Access, ApiServices, get_services, require_permission
from vorpal.plateforme.api.encoding import jsonable
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.idempotency import (
    IdempotencyRequest,
    IdempotencyStore,
    StoredResponse,
    make_idempotency_dependency,
)
from vorpal.plateforme.api.schemas import dgi as out
from vorpal.plateforme.api.schemas.declare import CONFLICT, contract

_VIEW_GUARD = require_permission("dgi.view")
_CERTIFY_GUARD = require_permission("dgi.certify")


def _module_api(access: Access, name: str) -> Any:
    api = getattr(access.tenant.module(name), "api", None)
    if api is None:
        raise ApiError(503, "module_unavailable", "Le module n'est pas prêt pour cette entreprise.")
    return api


def _view(access: Annotated[Access, Depends(_VIEW_GUARD)]) -> Access:
    _module_api(access, "dgi")
    return access


def _certify(access: Annotated[Access, Depends(_CERTIFY_GUARD)]) -> Access:
    _module_api(access, "dgi")
    return access


View = Annotated[Access, Depends(_view)]
Certify = Annotated[Access, Depends(_certify)]
ServicesDep = Annotated[ApiServices, Depends(get_services)]
Key = Annotated[IdempotencyRequest, Depends(make_idempotency_dependency(required=True))]
Serial = Annotated[str, Path(min_length=1, max_length=128)]
Scenario = Literal["accept", "reject", "outage"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubmitIn(_Body):
    invoice_id: str = Field(min_length=1, max_length=64)
    scenario: Scenario = "accept"


class RetryIn(_Body):
    scenario: Scenario = "accept"


def _entry(value: Any) -> dict[str, Any]:
    return {**cast("dict[str, Any]", jsonable(value)), "simulator": True}


def _run(
    access: Access,
    services: ApiServices,
    idem: IdempotencyRequest,
    action: str,
    call: Callable[[], Any],
) -> Response:
    def operation() -> StoredResponse:
        try:
            result = _entry(call())
        except ComplianceError as exc:
            raise ApiError(422, exc.code, exc.message) from exc
        who = access.user.username if access.principal.operateur_vorpal else access.principal.utilisateur_id
        access.tenant.audit.record(
            who, action, "dgi_simulation", result["serial_number"], before={}, after={"status": result["status"]}
        )
        return StoredResponse(200, result, {})

    return idem.execute(
        IdempotencyStore(services.control_engine),
        entreprise_id=access.tenant.entreprise_id,
        user_id=access.principal.utilisateur_id,
        operation=operation,
    )


router = APIRouter(tags=["DGI (simulateur)"])


@router.get("/dgi/entries", response_model=None, responses=contract(out.DgiEntryList))
def list_entries(access: View) -> Response:
    items = [_entry(e) for e in _module_api(access, "dgi").entries()]
    return JSONResponse({"simulator": True, "items": items}, headers={"Cache-Control": "no-store"})


@router.post("/dgi/submissions", response_model=None, responses=contract(out.DgiEntryOut, errors=CONFLICT))
def submit(body: SubmitIn, access: Certify, services: ServicesDep, idem: Key) -> Response:
    def call() -> Any:
        source, cancelled = _module_api(access, "ventes").fiscal_source(access.user, body.invoice_id)
        return _module_api(access, "dgi").submit(source, cancelled=cancelled, scenario=body.scenario)

    return _run(access, services, idem, "dgi.simulation.submit", call)


@router.post(
    "/dgi/entries/{serial_number}/retry", response_model=None, responses=contract(out.DgiEntryOut, errors=CONFLICT)
)
def retry(serial_number: Serial, body: RetryIn, access: Certify, services: ServicesDep, idem: Key) -> Response:
    def call() -> Any:
        source, cancelled = _module_api(access, "ventes").fiscal_source_by_number(access.user, serial_number)
        return _module_api(access, "dgi").retry(source, cancelled=cancelled, scenario=body.scenario)

    return _run(access, services, idem, "dgi.simulation.retry", call)
