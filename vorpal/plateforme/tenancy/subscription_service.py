"""Service d'abonnement (brique C7) : écriture, application à l'entreprise, sessions, journal, balayage.

Chaque changement est UNE transaction de la base de contrôle : ligne d'abonnement, statut de
l'entreprise, révocation des sessions de CETTE entreprise (R5, R6) et lignes de ``journal_licences``
(ancien état, nouvel état, motif, opérateur) réussissent ou échouent ensemble. Les rappels après
validation (invalidation du cache de l'API, ``TenantRuntime.invalidate``) ne défont jamais un changement
déjà validé : un cache qui échoue est consigné, et le délai de revérification (30 s) borne l'effet.

Aucun compte opérateur n'existe (décision n°1) : l'opérateur est un nom saisi à la main, journalisé dans
``details.operateur`` (``acteur_id`` reste nul, décision n°9).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import NotFoundError, ValidationError
from vorpal.plateforme.control.models import ABONNEMENT_STATUTS, Abonnement, Entreprise
from vorpal.plateforme.security.clock import Clock, utc_now
from vorpal.plateforme.tenancy.subscription import (
    IMPLICIT_STATE,
    SubscriptionState,
    effective_status,
    reference_day,
)
from vorpal.plateforme.tenancy.subscription_apply import (
    ChangeResult,
    apply_change,
    check_operator,
    check_reason,
    state_of,
)

Hook = Callable[[str], None]
MAX_GRACE_DAYS = 365
SYSTEM_OPERATOR = "systeme"


class _Unset:
    """Valeur « non fournie » : ``None`` est une valeur valable pour l'échéance (la supprimer)."""


UNSET = _Unset()


@dataclass(frozen=True)
class SweepReport:
    changes: tuple[ChangeResult, ...]
    errors: tuple[tuple[str, str], ...]  # (slug, type de l'erreur) : jamais de message brut


class SubscriptionService:
    def __init__(
        self,
        control_engine: Engine,
        *,
        clock: Clock = utc_now,
        on_change: Sequence[Hook] = (),
        on_company_status_change: Sequence[Hook] = (),
        logger: logging.Logger | None = None,
    ) -> None:
        self._control = control_engine
        self._clock = clock
        self._on_change = tuple(on_change)  # ex. : cache de la garde d'abonnement de l'API
        self._on_company = tuple(on_company_status_change)  # ex. : TenantRuntime.invalidate
        self._log = logger or logging.getLogger("vorpal.plateforme.tenancy")

    # -- lecture -------------------------------------------------------------------------------------
    def find_company_id(self, slug: str) -> str:
        with Session(self._control) as db:
            found = db.scalar(select(Entreprise.id).where(Entreprise.slug == slug))
        if found is None:
            raise NotFoundError(f"Entreprise inconnue : {slug}.", code="company_not_found")
        return found

    def read(self, entreprise_id: str) -> SubscriptionState | None:
        with Session(self._control) as db:
            row = db.scalar(select(Abonnement).where(Abonnement.entreprise_id == entreprise_id))
            return state_of(row)

    # -- changement manuel -----------------------------------------------------------------------------
    def update(
        self,
        entreprise_id: str,
        *,
        operateur: str,
        motif: str,
        statut: str | None = None,
        echeance: date | _Unset | None = UNSET,
        delai_grace_jours: int | None = None,
    ) -> ChangeResult:
        """Change statut, échéance et/ou délai de grâce ; sans effet (ni écriture ni journal) si rien ne change.

        Une entreprise sans ligne reçoit la sienne (un seul événement ``subscription_created``).
        """
        who, why = check_operator(operateur), check_reason(motif)
        if statut is not None and statut not in ABONNEMENT_STATUTS:
            raise ValidationError(
                f"Statut inconnu « {statut} » : {', '.join(ABONNEMENT_STATUTS)}.", code="invalid_status"
            )
        if delai_grace_jours is not None and not 0 <= delai_grace_jours <= MAX_GRACE_DAYS:
            raise ValidationError(
                f"Délai de grâce de 0 à {MAX_GRACE_DAYS} jours.", code="invalid_grace_days"
            )
        with Session(self._control) as db:
            company, row = self._lock(db, entreprise_id)
            avant = state_of(row)
            base = avant or IMPLICIT_STATE
            target = SubscriptionState(
                statut=statut or base.statut,
                echeance_le=base.echeance_le if isinstance(echeance, _Unset) else echeance,
                delai_grace_jours=base.delai_grace_jours if delai_grace_jours is None else delai_grace_jours,
            )
            result = apply_change(
                db, company, row, avant, target, motif=why, operateur=who, auto=False, now=self._clock()
            )
            db.commit()
        if result.changed:
            self._after_commit(result)
        return result

    # -- balayage ----------------------------------------------------------------------------------------
    def sweep(self, *, operateur: str = SYSTEM_OPERATOR, dry_run: bool = False) -> SweepReport:
        """Matérialise ce que la lecture sait déjà : grâce, suspension, statut de l'entreprise, sessions.

        Idempotent (une seconde exécution le même jour ne change rien) ; une entreprise en erreur n'arrête
        pas les autres. ``dry_run`` exécute le même calcul puis annule : rien n'est écrit, aucun rappel.
        """
        who = check_operator(operateur)
        with Session(self._control) as db:
            ids = list(
                db.scalars(
                    select(Abonnement.entreprise_id)
                    .join(Entreprise, Entreprise.id == Abonnement.entreprise_id)
                    .where(Entreprise.statut.in_(("active", "suspendue")))
                    .order_by(Entreprise.slug)
                )
            )
        changes: list[ChangeResult] = []
        errors: list[tuple[str, str]] = []
        for entreprise_id in ids:
            try:
                result = self._sweep_one(entreprise_id, who, dry_run)
            except Exception as exc:
                self._log.exception("Balayage d'abonnement : entreprise %s en erreur.", entreprise_id)
                errors.append((entreprise_id, type(exc).__name__))
            else:
                if result is not None and result.changed:
                    changes.append(result)
        return SweepReport(tuple(changes), tuple(errors))

    def _sweep_one(self, entreprise_id: str, operateur: str, dry_run: bool) -> ChangeResult | None:
        today = reference_day(self._clock())
        with Session(self._control) as db:
            company, row = self._lock(db, entreprise_id)
            avant = state_of(row)
            if avant is None or company.statut not in ("active", "suspendue"):
                return None
            effective = effective_status(avant, today)
            motif = (
                f"Échéance dépassée au {today.isoformat()}"
                if effective.automatique
                else "Réalignement du statut de l'entreprise sur l'abonnement"
            )
            target = replace(avant, statut=effective.statut)
            result = apply_change(
                db, company, row, avant, target, motif=motif, operateur=operateur, auto=True,
                now=self._clock(),
            )
            if dry_run or not result.changed:
                db.rollback()
                if dry_run:
                    return result
                return None
            db.commit()
        self._after_commit(result)
        return result

    # -- noyau commun --------------------------------------------------------------------------------------
    @staticmethod
    def _lock(db: Session, entreprise_id: str) -> tuple[Entreprise, Abonnement | None]:
        company = db.get(Entreprise, entreprise_id, with_for_update=True)
        if company is None:
            raise NotFoundError("Entreprise introuvable.", code="company_not_found")
        row = db.scalar(
            select(Abonnement).where(Abonnement.entreprise_id == entreprise_id).with_for_update()
        )
        return company, row

    def _after_commit(self, result: ChangeResult) -> None:
        hooks = list(self._on_change)
        if result.entreprise_avant != result.entreprise_apres or result.sessions_revoquees:
            hooks += self._on_company
        for hook in hooks:
            try:
                hook(result.entreprise_id)
            except Exception:
                self._log.exception("Rappel après changement d'abonnement en échec (%s).", result.slug)
