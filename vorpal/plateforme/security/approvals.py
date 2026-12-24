"""Séparation des tâches (brique B7, ADR-032) : politiques, demandes d'approbation, moteur de contrôle.

Deux réglages indépendants par entreprise et par opération, désactivés par défaut :

- ``createur_distinct`` : le créateur d'un objet ne peut ni le valider ni approuver sa validation ;
- ``seuil`` : au-delà (strictement) du montant, une DEUXIÈME personne doit approuver.

Le moteur ne connaît aucun module (R1) : l'appelant fournit la cible (identifiant, version, empreinte du
corps, montant) et le créateur. Une approbation est à usage unique, expire après 72 h et se consomme par
compare-and-swap. Politiques, demandes et journal vivent dans la base de contrôle ; chaque changement
d'état est journalisé dans la même transaction.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.orm import Session

from vorpal.core import Currency
from vorpal.core.errors import VorpalError
from vorpal.plateforme.control.models import (
    DemandeApprobation,
    JournalControle,
    PolitiqueApprobation,
)
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now

#: opération -> permission exigée pour la demander, la valider ou l'exécuter.
OPERATIONS: dict[str, str] = {
    "achats.approve": "achats.approve",
    "ventes.invoice.issue": "ventes.confirm",
    "ventes.invoice.cancel": "ventes.admin",
    "ventes.invoice.credit": "ventes.admin",
    "ventes.payment.cancel": "ventes.admin",
}
TTL = timedelta(hours=72)
EN_ATTENTE, APPROUVEE, REJETEE, ANNULEE, CONSOMMEE = (
    "en_attente", "approuvee", "rejetee", "annulee", "consommee"
)  # fmt: skip
EXPIREE = "expiree"  # calculé à la lecture, jamais stocké
_MAX_THRESHOLD = Decimal("1e15")
_LIST_LIMIT = 100


class ApprovalError(VorpalError):
    """Refus de la séparation des tâches (``code`` stable)."""


def approval_required() -> ApprovalError:
    return ApprovalError(
        "Cette opération doit être approuvée par une autre personne.", code="approval_required"
    )


def self_approval() -> ApprovalError:
    return ApprovalError(
        "La séparation des tâches interdit de valider ce que vous avez créé ou demandé.",
        code="self_approval_forbidden",
    )


def _not_found() -> ApprovalError:
    return ApprovalError("Demande d'approbation introuvable.", code="approval_not_found")


def _not_pending() -> ApprovalError:
    return ApprovalError("La demande n'est plus en attente.", code="approval_not_pending")


@dataclass(frozen=True)
class Policy:
    operation: str
    createur_distinct: bool = False
    seuil: Decimal | None = None
    devise: str | None = None

    @property
    def active(self) -> bool:
        return self.createur_distinct or self.seuil is not None

    def exceeded(self, amount: Decimal | None, currency: str | None) -> bool:
        """Seuil STRICTEMENT dépassé ; montant illisible ou autre devise = dépassé (échec fermé)."""
        if self.seuil is None:
            return False
        if amount is None or not amount.is_finite() or currency != self.devise:
            return True
        return amount > self.seuil

    def as_json(self) -> dict[str, object]:
        seuil = None if self.seuil is None else {"amount": format(self.seuil, "f"), "currency": self.devise}
        return {"operation": self.operation, "createur_distinct": self.createur_distinct, "seuil": seuil}


@dataclass(frozen=True)
class Target:
    """L'objet visé par l'opération, tel que le SERVEUR l'a lu."""

    id: str
    version: int
    fingerprint: str
    amount: Decimal | None = None
    currency: str | None = None


@dataclass(frozen=True)
class Person:
    id: str
    email: str


@dataclass(frozen=True)
class Approval:
    id: str
    operation: str
    target_id: str
    target_version: int
    status: str
    requester_id: str
    approver_id: str | None
    amount: str | None
    currency: str | None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    consumed_at: datetime | None


def fingerprint(body: Any) -> str:
    """Empreinte du corps validé (``None`` = opération sans corps)."""
    canonical = json.dumps(body or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_threshold(amount: str, currency: str) -> tuple[Decimal, str]:
    try:
        value = Decimal(amount.strip())
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value < 0 or value >= _MAX_THRESHOLD:
        raise ApprovalError("Montant de seuil invalide.", code="invalid_threshold")
    if currency not in {c.value for c in Currency}:
        raise ApprovalError("Devise de seuil inconnue.", code="invalid_threshold")
    return value, currency


class ApprovalService:
    def __init__(self, control: Engine, *, clock: Clock = utc_now) -> None:
        self._control = control
        self._clock = clock

    def _now(self) -> datetime:
        return as_utc(self._clock())

    # -- politiques -----------------------------------------------------------------------------
    @staticmethod
    def _policy_of(row: PolitiqueApprobation | None, operation: str) -> Policy:
        if row is None:
            return Policy(operation)
        seuil = None if row.seuil_montant is None else Decimal(row.seuil_montant)
        return Policy(operation, row.createur_distinct, seuil, row.seuil_devise)

    def policy(self, entreprise_id: str, operation: str) -> Policy:
        with Session(self._control) as db:
            row = db.get(PolitiqueApprobation, (entreprise_id, operation))
            return self._policy_of(row, operation)

    def policies(self, entreprise_id: str) -> list[Policy]:
        return [self.policy(entreprise_id, operation) for operation in OPERATIONS]

    def set_policies(
        self, entreprise_id: str, actor_id: str, wanted: Sequence[Policy]
    ) -> list[tuple[Policy, Policy]]:
        """Remplace les réglages des opérations fournies ; renvoie les (ancien, nouveau) modifiés."""
        changes: list[tuple[Policy, Policy]] = []
        with Session(self._control) as db:
            for new in wanted:
                row = db.get(PolitiqueApprobation, (entreprise_id, new.operation))
                old = self._policy_of(row, new.operation)
                if old == new:
                    continue
                if row is None:
                    row = PolitiqueApprobation(entreprise_id=entreprise_id, operation=new.operation)
                    db.add(row)
                row.createur_distinct = new.createur_distinct
                row.seuil_montant = None if new.seuil is None else format(new.seuil, "f")
                row.seuil_devise = new.devise
                row.modifie_le = self._now()
                self._journal(
                    db, entreprise_id, actor_id, "approval.policy.update",
                    {"avant": old.as_json(), "apres": new.as_json()},
                )  # fmt: skip
                changes.append((old, new))
            db.commit()
        return changes

    # -- moteur ---------------------------------------------------------------------------------
    def check(
        self,
        entreprise_id: str,
        operation: str,
        target: Target,
        actor: Person,
        creator: str | None,
        *,
        approver_allowed: Callable[[str], bool],
    ) -> str | None:
        """Autorise l'opération ou lève. Renvoie l'approbation CONSOMMÉE (à rendre si l'opération échoue)."""
        policy = self.policy(entreprise_id, operation)
        if not policy.active:
            return None
        if policy.createur_distinct and creator is not None and creator == actor.email:
            raise self_approval()
        required = (policy.createur_distinct and creator is None) or policy.exceeded(
            target.amount, target.currency
        )
        if not required:
            return None
        used = self._consume(entreprise_id, operation, target, actor, approver_allowed)
        if used is None:
            raise approval_required()
        return used

    def _matching(
        self, entreprise_id: str, operation: str, target: Target, actor_id: str, statuses: Sequence[str]
    ) -> list[DemandeApprobation]:
        d = DemandeApprobation
        with Session(self._control) as db:
            return list(
                db.scalars(
                    select(d)
                    .where(
                        d.entreprise_id == entreprise_id,
                        d.operation == operation,
                        d.cible_id == target.id,
                        d.cible_version == target.version,
                        d.empreinte == target.fingerprint,
                        d.demandeur_id == actor_id,
                        d.statut.in_(statuses),
                        d.expire_le > self._now(),
                    )
                    .order_by(d.cree_le)
                )
            )

    def _consume(
        self,
        entreprise_id: str,
        operation: str,
        target: Target,
        actor: Person,
        approver_allowed: Callable[[str], bool],
    ) -> str | None:
        for row in self._matching(entreprise_id, operation, target, actor.id, (APPROUVEE,)):
            if row.valideur_id is None or not approver_allowed(row.valideur_id):
                continue  # l'approbateur a perdu son droit : son accord ne vaut plus
            moved = self._move(
                row.id, entreprise_id, actor.id, (APPROUVEE,), "approval.consume",
                statut=CONSOMMEE, consommee_le=self._now(),
            )  # fmt: skip
            if moved:
                return row.id
        return None

    def release(self, entreprise_id: str, approval_id: str, actor_id: str) -> None:
        """L'opération a échoué : l'approbation redevient utilisable."""
        self._move(
            approval_id, entreprise_id, actor_id, (CONSOMMEE,), "approval.release",
            statut=APPROUVEE, consommee_le=None, unexpired=False,
        )  # fmt: skip

    # -- demandes -------------------------------------------------------------------------------
    def request(
        self, entreprise_id: str, operation: str, target: Target, actor: Person, creator: str | None
    ) -> Approval:
        if self.policy(entreprise_id, operation).createur_distinct and creator == actor.email:
            raise self_approval()  # aucune approbation ne pourrait servir
        for row in self._matching(entreprise_id, operation, target, actor.id, (EN_ATTENTE, APPROUVEE)):
            return self._view(row)
        now = self._now()
        row = DemandeApprobation(
            id=str(uuid.uuid4()), entreprise_id=entreprise_id, operation=operation, cible_id=target.id,
            cible_version=target.version, empreinte=target.fingerprint, demandeur_id=actor.id,
            createur=creator, montant=None if target.amount is None else format(target.amount, "f"),
            devise=target.currency, statut=EN_ATTENTE, cree_le=now, expire_le=now + TTL,
        )  # fmt: skip
        row_id = row.id
        with Session(self._control) as db:
            db.add(row)
            self._journal(
                db, entreprise_id, actor.id, "approval.request",
                {"demande": row_id, "operation": operation, "cible": target.id},
            )  # fmt: skip
            db.commit()
        return self.get(entreprise_id, row_id)

    def _row(self, entreprise_id: str, approval_id: str) -> DemandeApprobation:
        with Session(self._control) as db:
            row = db.get(DemandeApprobation, approval_id)
            if row is None or row.entreprise_id != entreprise_id:  # R6
                raise _not_found()
            return row

    def get(self, entreprise_id: str, approval_id: str) -> Approval:
        return self._view(self._row(entreprise_id, approval_id))

    def visible(self, entreprise_id: str, user_id: str, operations: Sequence[str]) -> list[Approval]:
        """Mes demandes, plus celles des opérations que je peux valider (100 plus récentes)."""
        d = DemandeApprobation
        with Session(self._control) as db:
            rows = db.scalars(
                select(d)
                .where(
                    d.entreprise_id == entreprise_id,
                    or_(d.demandeur_id == user_id, d.operation.in_(list(operations))),
                )
                .order_by(d.cree_le.desc(), d.id)
                .limit(_LIST_LIMIT)
            )
            return [self._view(r) for r in rows]

    def decide(
        self, entreprise_id: str, approval_id: str, actor: Person, *, approve: bool
    ) -> Approval:
        """Approuve ou rejette. La permission de l'opération est vérifiée par l'appelant."""
        row = self._row(entreprise_id, approval_id)
        if row.demandeur_id == actor.id:
            raise self_approval()
        policy = self.policy(entreprise_id, row.operation)
        if approve and policy.createur_distinct and row.createur == actor.email:
            raise self_approval()
        moved = self._move(
            row.id, entreprise_id, actor.id, (EN_ATTENTE,),
            "approval.approve" if approve else "approval.reject",
            statut=APPROUVEE if approve else REJETEE, valideur_id=actor.id, decide_le=self._now(),
        )  # fmt: skip
        if not moved:
            raise _not_pending()
        return self.get(entreprise_id, approval_id)

    def cancel(self, entreprise_id: str, approval_id: str, actor: Person) -> Approval:
        row = self._row(entreprise_id, approval_id)
        if row.demandeur_id != actor.id:
            raise ApprovalError("Seul le demandeur peut annuler sa demande.", code="permission_denied")
        moved = self._move(
            row.id, entreprise_id, actor.id, (EN_ATTENTE, APPROUVEE), "approval.cancel", statut=ANNULEE
        )
        if not moved:
            raise _not_pending()
        return self.get(entreprise_id, approval_id)

    # -- aides ----------------------------------------------------------------------------------
    def _move(
        self,
        approval_id: str,
        entreprise_id: str,
        actor_id: str,
        sources: Sequence[str],
        action: str,
        *,
        unexpired: bool = True,
        **values: Any,
    ) -> bool:
        """Compare-and-swap sur le statut ; journalisé dans la même transaction."""
        d = DemandeApprobation
        conditions = [d.id == approval_id, d.entreprise_id == entreprise_id, d.statut.in_(sources)]
        if unexpired:
            conditions.append(d.expire_le > self._now())
        with Session(self._control) as db:
            done = db.execute(
                update(d).where(*conditions).values(**values),
                execution_options={"synchronize_session": False},
            )
            if not (isinstance(done, CursorResult) and done.rowcount == 1):
                db.rollback()
                return False
            self._journal(db, entreprise_id, actor_id, action, {"demande": approval_id})
            db.commit()
        return True

    @staticmethod
    def _journal(
        db: Session, entreprise_id: str, actor_id: str, action: str, details: dict[str, Any]
    ) -> None:
        db.add(
            JournalControle(
                acteur_id=actor_id, entreprise_id=entreprise_id, action=action, details=details
            )
        )

    def _view(self, row: DemandeApprobation) -> Approval:
        status = row.statut
        if status in (EN_ATTENTE, APPROUVEE) and as_utc(row.expire_le) <= self._now():
            status = EXPIREE
        return Approval(
            row.id, row.operation, row.cible_id, row.cible_version, status, row.demandeur_id,
            row.valideur_id, row.montant, row.devise, as_utc(row.cree_le), as_utc(row.expire_le),
            None if row.decide_le is None else as_utc(row.decide_le),
            None if row.consommee_le is None else as_utc(row.consommee_le),
        )  # fmt: skip
