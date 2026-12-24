"""Garde HTTP de la séparation des tâches (brique B7) : entre la route et le service métier.

``approval_guard`` entoure l'appel métier, DANS la fonction ``operation()`` de l'idempotence : un rejeu
ne recontrôle ni ne reconsomme rien. Sans politique active, une seule lecture et rien ne change.
I1 (Achats) devra entourer son approbation de la même garde avec ``achats.approve``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.plateforme.api.deps import Access, ApiServices
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.routes.d6_support import mirror_audit
from vorpal.plateforme.audit.schema import AuditRow
from vorpal.plateforme.security.approvals import (
    OPERATIONS,
    ApprovalError,
    ApprovalService,
    Person,
    Target,
    fingerprint,
)
from vorpal.plateforme.security.rbac import core_user, is_allowed

_STATUS = {
    "approval_required": 403,
    "self_approval_forbidden": 403,
    "permission_denied": 403,
    "approval_not_found": 404,
    "approval_not_pending": 409,
    "invalid_threshold": 422,
}
_INVOICE_CREATED = ("INVOICE_CREATED", "INVOICE_CREATED_FROM_ORDER")
_PAYMENT_CREATED = ("PAYMENT_RECORDED",)


def service_of(services: ApiServices) -> ApprovalService:
    return ApprovalService(services.control_engine, clock=services.sessions.clock)


def person_of(access: Access) -> Person:
    return Person(access.principal.utilisateur_id, access.user.username)


def as_api_error(exc: ApprovalError, **extra: Any) -> ApiError:
    return ApiError(_STATUS.get(exc.code, 409), exc.code, exc.message, extra=extra or None)


def may(services: ApiServices, entreprise_id: str, user_id: str, operation: str) -> bool:
    """L'utilisateur, tel qu'il est MAINTENANT, a-t-il la permission de l'opération ?"""
    with Session(services.control_engine) as db:
        user = core_user(db, user_id, entreprise_id, services.known)
    return user.is_active and is_allowed(services.authz, user, OPERATIONS[operation])


def creator_of(access: Access, entity: str, entity_id: str, actions: tuple[str, ...]) -> str | None:
    """Courriel du créateur, lu dans l'audit de l'entreprise (S-7). ``None`` = introuvable."""
    with access.tenant.engine.connect() as conn:
        found = conn.execute(
            select(AuditRow.utilisateur)
            .where(AuditRow.entite == entity, AuditRow.entite_id == entity_id, AuditRow.action.in_(actions))
            .order_by(AuditRow.seq)
            .limit(1)
        ).scalar_one_or_none()
    return None if found is None else str(found)


def resolve_target(
    access: Access, sales: Any, operation: str, target_id: str, body: Any
) -> tuple[Target, str | None]:
    """Cible lue par le serveur (R4) : version, montant et créateur. 404 si l'objet n'existe pas."""
    actions: tuple[str, ...]
    if operation == "ventes.payment.cancel":
        payment, meta = sales.get_versioned("payments", target_id)
        money, entity, actions = payment.amount, "sales_payment", _PAYMENT_CREATED
    else:
        invoice, meta = sales.get_versioned("invoices", target_id)
        money, entity, actions = invoice.effective_total_ttc, "sales_invoice", _INVOICE_CREATED
    target = Target(target_id, meta.version, fingerprint(body), money.amount, money.currency.value)
    return target, creator_of(access, entity, target_id, actions)


@contextmanager
def approval_guard(
    access: Access,
    services: ApiServices,
    sales: Any,
    operation: str,
    target_id: str,
    body: Any = None,
) -> Iterator[None]:
    service = service_of(services)
    entreprise_id = access.tenant.entreprise_id
    if not service.policy(entreprise_id, operation).active:
        yield
        return
    target, creator = resolve_target(access, sales, operation, target_id, body)
    actor = person_of(access)
    try:
        used = service.check(
            entreprise_id, operation, target, actor, creator,
            approver_allowed=lambda user_id: may(services, entreprise_id, user_id, operation),
        )  # fmt: skip
    except ApprovalError as exc:
        raise as_api_error(exc, operation=operation, target_id=target_id) from None
    try:
        yield
    except BaseException:
        if used is not None:
            service.release(entreprise_id, used, actor.id)
        raise
    if used is not None:
        mirror_audit(
            access, action="approval.consume", entity="approval", entity_id=used,
            before={"status": "approuvee"}, after={"status": "consommee", "operation": operation},
        )  # fmt: skip
