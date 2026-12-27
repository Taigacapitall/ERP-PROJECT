"""C6 : cycle de vie d'une entreprise (suspension, réactivation, suppression différée, export final).

La suspension et la réactivation passent par C7 (sessions révoquées, journal). L'état de la demande de
suppression est la dernière ligne ``company.deletion.*`` de ``journal_controle`` (aucune migration).

Ordre de la suppression : sauvegarde neuve, vérification G4, export lisible, verrou et nouveau contrôle,
statut ``archivee`` (que C7 ne modifie jamais), puis destruction. La ligne ``entreprises`` est conservée.
Une panne après le passage à ``archivee`` se reprend en relançant ``execute``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import NotFoundError, ValidationError
from vorpal.plateforme.control.models import (
    Abonnement,
    Entreprise,
    JournalControle,
    JournalLicence,
    Sauvegarde,
)
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now
from vorpal.plateforme.tenancy.lifecycle_rules import (
    MIN_DELAY_DAYS,
    Deletion,
    blockers,
    plan_deletion,
)
from vorpal.plateforme.tenancy.subscription import (
    IMPLICIT_STATE,
    SubscriptionState,
    effective_status,
    reference_day,
)
from vorpal.plateforme.tenancy.subscription_apply import check_operator, check_reason
from vorpal.plateforme.tenancy.subscription_service import UNSET, SubscriptionService

REQUESTED = "company.deletion.requested"
CANCELLED = "company.deletion.cancelled"
STARTED = "company.deletion.started"
DONE = "company.deletion.done"


def _refuse(message: str, code: str) -> ValidationError:
    return ValidationError(message, code=code)


class LifecycleService:
    def __init__(
        self,
        control: Engine,
        subscriptions: SubscriptionService,
        *,
        backups: Any = None,  # BackupService (G3)
        restorer: Any = None,  # RestoreService (G4)
        drop_database: Callable[[str], None] | None = None,  # TenantStrategy.drop
        clock: Clock = utc_now,
    ) -> None:
        self._control, self._subs, self._clock = control, subscriptions, clock
        self._backups, self._restorer, self._drop = backups, restorer, drop_database

    # -- suspension ------------------------------------------------------------------------------
    def suspend(self, entreprise_id: str, *, operateur: str, motif: str) -> None:
        self._company(entreprise_id, ("active", "suspendue"))
        self._subs.update(entreprise_id, operateur=operateur, motif=motif, statut="suspendu")

    def reactivate(
        self, entreprise_id: str, *, operateur: str, motif: str, echeance: Any = UNSET
    ) -> None:
        self._company(entreprise_id, ("active", "suspendue"))
        if self.pending(entreprise_id) is not None:
            raise _refuse("Annuler d'abord la demande de suppression.", "deletion_pending")
        current = self._subs.read(entreprise_id) or IMPLICIT_STATE
        due: date | None = current.echeance_le if echeance is UNSET else echeance
        target = SubscriptionState("actif", due, current.delai_grace_jours)
        if not effective_status(target, reference_day(self._clock())).allows_access:
            raise _refuse("Échéance dépassée : en fournir une nouvelle.", "due_date_expired")
        self._subs.update(
            entreprise_id, operateur=operateur, motif=motif, statut="actif", echeance=echeance
        )

    # -- demande de suppression -------------------------------------------------------------------
    def request_deletion(
        self, entreprise_id: str, *, operateur: str, motif: str, confirm: str,
        delay_days: int = MIN_DELAY_DAYS,
    ) -> Deletion:  # fmt: skip
        who, why = check_operator(operateur), check_reason(motif)
        company = self._company(entreprise_id, ("suspendue",))
        self._confirm(company, confirm)
        if self.pending(entreprise_id) is not None:
            raise _refuse("Une demande est déjà en cours.", "deletion_pending")
        try:
            plan = plan_deletion(as_utc(self._clock()), delay_days)
        except ValueError as exc:
            raise _refuse(str(exc), "invalid_delay") from None
        self._subs.update(entreprise_id, operateur=who, motif=why, statut="resilie")
        self._journal(
            entreprise_id, REQUESTED,
            {"operateur": who, "motif": why, "demandee_le": plan.requested_at.isoformat(),
             "echeance": plan.due_at.isoformat()},
        )  # fmt: skip
        return plan

    def cancel_deletion(self, entreprise_id: str, *, operateur: str, motif: str) -> None:
        """L'entreprise reste suspendue : la réactivation est un geste séparé."""
        who, why = check_operator(operateur), check_reason(motif)
        self._company(entreprise_id, ("active", "suspendue"))
        if self.pending(entreprise_id) is None:
            raise _refuse("Aucune demande à annuler.", "no_deletion_pending")
        self._journal(entreprise_id, CANCELLED, {"operateur": who, "motif": why})
        self._subs.update(entreprise_id, operateur=who, motif=why, statut="suspendu")

    def pending(self, entreprise_id: str) -> Deletion | None:
        """Demande en cours. Une réactivation postérieure (même faite par C7) l'annule."""
        with Session(self._control) as db:
            row = db.scalars(
                select(JournalControle)
                .where(
                    JournalControle.entreprise_id == entreprise_id,
                    JournalControle.action.in_((REQUESTED, CANCELLED, STARTED, DONE)),
                )
                .order_by(JournalControle.id.desc())
                .limit(1)
            ).one_or_none()
            if row is None or row.action in (CANCELLED, DONE):
                return None
            if row.action == STARTED:
                details = row.details["demande"]
            else:
                details = row.details
            plan = Deletion(
                datetime.fromisoformat(details["demandee_le"]),
                datetime.fromisoformat(details["echeance"]),
            )
            for event in db.scalars(
                select(JournalLicence).where(
                    JournalLicence.entreprise_id == entreprise_id,
                    JournalLicence.evenement == "company_status_changed",
                )
            ):
                if event.details.get("apres") == "active" and as_utc(event.cree_le) >= plan.requested_at:
                    return None
        return plan

    # -- exécution ----------------------------------------------------------------------------------
    def execute_deletion(
        self, entreprise_id: str, *, operateur: str, confirm: str, export_dir: Path
    ) -> None:
        if self._backups is None or self._restorer is None or self._drop is None:
            raise _refuse("Sauvegarde, vérification et stratégie sont obligatoires.", "not_configured")
        who = check_operator(operateur)
        company = self._company(entreprise_id, ("suspendue", "archivee"))
        self._confirm(company, confirm)
        plan = self.pending(entreprise_id)
        if company.statut != "archivee":
            self._prepare(entreprise_id, plan, who, Path(export_dir))
        elif plan is None:
            raise _refuse("Entreprise déjà archivée, rien à reprendre.", "company_archived")
        self._destroy(entreprise_id, who)

    def _check(self, db: Session, entreprise_id: str, plan: Deletion | None) -> Entreprise:
        company = db.get(Entreprise, entreprise_id, with_for_update=True)
        if company is None:
            raise NotFoundError("Entreprise introuvable.", code="company_not_found")
        status = db.scalar(select(Abonnement.statut).where(Abonnement.entreprise_id == entreprise_id))
        found = blockers(
            plan, company_status=company.statut, subscription_status=status,
            now=as_utc(self._clock()),
        )  # fmt: skip
        if found:
            raise _refuse("Suppression refusée : " + " ; ".join(found) + ".", "deletion_refused")
        return company

    def _prepare(self, entreprise_id: str, plan: Deletion | None, who: str, export_dir: Path) -> None:
        with Session(self._control) as db:
            self._check(db, entreprise_id, plan)  # avant tout travail coûteux
        if not export_dir.is_dir():
            raise _refuse("Dossier d'export introuvable.", "export_dir_missing")
        company = self._backups.company(entreprise_id=entreprise_id)
        backup = self._backups.backup(company)
        report = self._restorer.verify(backup.id)
        with Session(self._control) as db:
            row = db.get(Sauvegarde, backup.id)
            if not report.ok or row is None or row.statut != "verifiee":
                raise _refuse("Sauvegarde finale non vérifiée : rien n'est supprimé.", "backup_unverified")
        export = export_dir / f"export-final-{company.slug}-{backup.id}.zip"
        self._backups.export(company, export)
        with Session(self._control) as db:
            locked = self._check(db, entreprise_id, self.pending(entreprise_id))
            assert plan is not None  # garanti par _check
            locked.statut, locked.modifie_le = "archivee", self._clock()
            db.add(
                JournalControle(
                    acteur_id=None, entreprise_id=entreprise_id, action=STARTED,
                    details={
                        "operateur": who, "sauvegarde_id": backup.id, "export": str(export),
                        "demande": {"demandee_le": plan.requested_at.isoformat(),
                                    "echeance": plan.due_at.isoformat()},
                    },
                )
            )  # fmt: skip
            db.commit()

    def _destroy(self, entreprise_id: str, who: str) -> None:
        assert self._drop is not None
        company = self._backups.company(entreprise_id=entreprise_id)
        with self._backups.lock(entreprise_id):
            # Copies laissées par une restauration G4 : elles contiennent aussi les données.
            for name in [*self._restorer.kept_databases(company.slug), company.database]:
                self._drop(name)
            with Session(self._control) as db:
                row = db.get(Entreprise, entreprise_id, with_for_update=True)
                assert row is not None
                row.nom_base = row.identifiants_chiffres = row.modules_actifs = None
                row.etat_provisionnement = "non_provisionnee"
                row.modifie_le = self._clock()
                db.add(
                    JournalControle(
                        acteur_id=None, entreprise_id=entreprise_id, action=DONE,
                        details={"operateur": who, "base": company.database},
                    )
                )
                db.commit()

    # -- utilitaires ----------------------------------------------------------------------------------
    def _company(self, entreprise_id: str, allowed: tuple[str, ...]) -> Entreprise:
        with Session(self._control) as db:
            company = db.get(Entreprise, entreprise_id)
            if company is None:
                raise NotFoundError("Entreprise introuvable.", code="company_not_found")
            if company.statut not in allowed:
                raise _refuse(f"Impossible : entreprise « {company.statut} ».", "invalid_company_status")
            db.expunge(company)
            return company

    @staticmethod
    def _confirm(company: Entreprise, confirm: str) -> None:
        if confirm != company.slug:
            raise _refuse("La confirmation doit être le slug exact.", "confirmation_required")

    def _journal(self, entreprise_id: str, action: str, details: dict[str, Any]) -> None:
        with Session(self._control) as db:
            db.add(JournalControle(acteur_id=None, entreprise_id=entreprise_id, action=action, details=details))
            db.commit()
