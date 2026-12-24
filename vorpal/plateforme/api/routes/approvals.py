"""Politiques de séparation des tâches et demandes d'approbation (brique B7).

- Réglage des politiques : ``plateforme.company``, audité avec ancien et nouvel état.
- Demandes : l'opération décide de la permission exigée (pour demander comme pour décider).
- Le montant, la version et le créateur sont lus par le serveur, jamais fournis par le client (R4).
- L'entreprise est celle de la session (R5) ; une demande d'une autre entreprise est introuvable.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vorpal.plateforme.api.approval_gate import (
    as_api_error,
    may,
    person_of,
    resolve_target,
    service_of,
)
from vorpal.plateforme.api.deps import Access, ApiServices, require_company, require_permission
from vorpal.plateforme.api.encoding import iso_utc
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.modules.ventes import CreditNoteIn, ReasonIn, sales_api
from vorpal.plateforme.api.routes.d6_support import ServicesDep, mirror_audit
from vorpal.plateforme.api.schemas.approvals import (
    ApprovalList,
    ApprovalOperation,
    ApprovalOut,
    PolicyList,
)
from vorpal.plateforme.api.schemas.declare import CONFLICT, contract
from vorpal.plateforme.security.approvals import (
    OPERATIONS,
    Approval,
    ApprovalError,
    Policy,
    parse_threshold,
)

router = APIRouter(tags=["Approbations"])

SETTINGS = require_permission("plateforme.company")
COMPANY = require_company()
ApprovalId = Annotated[str, Path(min_length=1, max_length=64)]
_BODIES: dict[str, type[BaseModel]] = {
    "ventes.invoice.cancel": ReasonIn,
    "ventes.invoice.credit": CreditNoteIn,
}


class ThresholdIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: str = Field(min_length=1, max_length=32)
    currency: str = Field(min_length=3, max_length=3)


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: ApprovalOperation
    createur_distinct: bool = False
    seuil: ThresholdIn | None = None


class PoliciesIn(BaseModel):
    """Les opérations absentes gardent leur réglage."""

    model_config = ConfigDict(extra="forbid")

    items: list[PolicyIn] = Field(min_length=1, max_length=len(OPERATIONS))


class ApprovalIn(BaseModel):
    """``payload`` : le corps exact de l'appel d'origine (avoir, annulation) ; absent sinon."""

    model_config = ConfigDict(extra="forbid")

    operation: ApprovalOperation
    target_id: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] | None = None


def _policies_json(access: Access, services: ApiServices) -> dict[str, Any]:
    found = service_of(services).policies(access.tenant.entreprise_id)
    return {"items": [p.as_json() for p in found]}


def _json(item: Approval) -> dict[str, Any]:
    money = None
    if item.amount is not None and item.currency is not None:
        money = {"amount": item.amount, "currency": item.currency}
    return {
        "id": item.id,
        "operation": item.operation,
        "target_id": item.target_id,
        "target_version": item.target_version,
        "status": item.status,
        "requester_id": item.requester_id,
        "approver_id": item.approver_id,
        "montant": money,
        "created_at": iso_utc(item.created_at),
        "expires_at": iso_utc(item.expires_at),
        "decided_at": None if item.decided_at is None else iso_utc(item.decided_at),
        "consumed_at": None if item.consumed_at is None else iso_utc(item.consumed_at),
    }


def _require(access: Access, services: ApiServices, operation: str) -> None:
    if not may(services, access.tenant.entreprise_id, access.principal.utilisateur_id, operation):
        raise ApiError(
            403,
            "permission_denied",
            "Vous n'avez pas la permission d'effectuer cette action.",
            extra={"permission": OPERATIONS[operation]},
        )


def _trace(access: Access, action: str, item: Approval) -> None:
    mirror_audit(
        access, action=action, entity="approval", entity_id=item.id, before={},
        after={"status": item.status, "operation": item.operation, "target_id": item.target_id},
    )  # fmt: skip


@router.get("/approval-policies", responses=contract(PolicyList))
def get_policies(access: Annotated[Access, Depends(SETTINGS)], services: ServicesDep) -> JSONResponse:
    return JSONResponse(_policies_json(access, services))


@router.put("/approval-policies", responses=contract(PolicyList))
def put_policies(
    body: PoliciesIn, access: Annotated[Access, Depends(SETTINGS)], services: ServicesDep
) -> JSONResponse:
    if access.principal.operateur_vorpal:  # C5 : le support ne change pas la séparation des tâches
        raise ApiError(
            403,
            "permission_denied",
            "Le support ne peut pas modifier les règles d'approbation.",
            extra={"permission": "plateforme.company"},
        )
    names = [item.operation for item in body.items]
    if len(set(names)) != len(names):
        raise ApiError(422, "validation_error", "Une opération figure deux fois.")
    wanted: list[Policy] = []
    try:
        for item in body.items:
            seuil, devise = None, None
            if item.seuil is not None:
                seuil, devise = parse_threshold(item.seuil.amount, item.seuil.currency)
            wanted.append(Policy(item.operation, item.createur_distinct, seuil, devise))
    except ApprovalError as exc:
        raise as_api_error(exc) from None
    changes = service_of(services).set_policies(
        access.tenant.entreprise_id, access.principal.utilisateur_id, wanted
    )
    for old, new in changes:
        mirror_audit(
            access, action="approval.policy.update", entity="approval_policy",
            entity_id=new.operation, before=old.as_json(), after=new.as_json(),
        )  # fmt: skip
    return JSONResponse(_policies_json(access, services))


@router.post(
    "/approvals", status_code=201, responses=contract(ApprovalOut, status=201, errors=CONFLICT)
)
def create_approval(
    body: ApprovalIn, access: Annotated[Access, Depends(COMPANY)], services: ServicesDep
) -> JSONResponse:
    _require(access, services, body.operation)
    if not body.operation.startswith("ventes."):
        raise ApiError(
            422, "approval_operation_unavailable", "Cette opération n'a pas encore d'appel à approuver."
        )
    model = _BODIES.get(body.operation)
    payload: dict[str, Any] | None = None
    if model is None:
        if body.payload:
            raise ApiError(422, "validation_error", "Cette opération n'a pas de corps.")
    else:
        try:
            payload = model.model_validate(body.payload or {}).model_dump(mode="json")
        except ValidationError:
            raise ApiError(422, "validation_error", "Corps de l'opération invalide.") from None
    target, creator = resolve_target(access, sales_api(access), body.operation, body.target_id, payload)
    try:
        item = service_of(services).request(
            access.tenant.entreprise_id, body.operation, target, person_of(access), creator
        )
    except ApprovalError as exc:
        raise as_api_error(exc) from None
    _trace(access, "approval.request", item)
    return JSONResponse(_json(item), status_code=201)


@router.get("/approvals", responses=contract(ApprovalList))
def list_approvals(access: Annotated[Access, Depends(COMPANY)], services: ServicesDep) -> JSONResponse:
    entreprise_id, user_id = access.tenant.entreprise_id, access.principal.utilisateur_id
    allowed = [op for op in OPERATIONS if may(services, entreprise_id, user_id, op)]
    items = service_of(services).visible(entreprise_id, user_id, allowed)
    return JSONResponse({"items": [_json(i) for i in items]})


def _decide(access: Access, services: ApiServices, approval_id: str, *, approve: bool) -> JSONResponse:
    service, entreprise_id = service_of(services), access.tenant.entreprise_id
    try:
        _require(access, services, service.get(entreprise_id, approval_id).operation)
        item = service.decide(entreprise_id, approval_id, person_of(access), approve=approve)
    except ApprovalError as exc:
        raise as_api_error(exc) from None
    _trace(access, "approval.approve" if approve else "approval.reject", item)
    return JSONResponse(_json(item))


@router.post("/approvals/{approval_id}/approve", responses=contract(ApprovalOut, errors=CONFLICT))
def approve_approval(
    approval_id: ApprovalId, access: Annotated[Access, Depends(COMPANY)], services: ServicesDep
) -> JSONResponse:
    return _decide(access, services, approval_id, approve=True)


@router.post("/approvals/{approval_id}/reject", responses=contract(ApprovalOut, errors=CONFLICT))
def reject_approval(
    approval_id: ApprovalId, access: Annotated[Access, Depends(COMPANY)], services: ServicesDep
) -> JSONResponse:
    return _decide(access, services, approval_id, approve=False)


@router.post("/approvals/{approval_id}/cancel", responses=contract(ApprovalOut, errors=CONFLICT))
def cancel_approval(
    approval_id: ApprovalId, access: Annotated[Access, Depends(COMPANY)], services: ServicesDep
) -> JSONResponse:
    try:
        item = service_of(services).cancel(access.tenant.entreprise_id, approval_id, person_of(access))
    except ApprovalError as exc:
        raise as_api_error(exc) from None
    _trace(access, "approval.cancel", item)
    return JSONResponse(_json(item))
