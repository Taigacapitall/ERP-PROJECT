"""Planificateur (G2) : transforme des échéances récurrentes en tâches, sans doublon ni rafale.

Table ``planifications`` (base de contrôle). Les DÉFINITIONS (nom, type, portée, récurrence) viennent du code
(``sync``) ; l'état (prochaine échéance, dernière exécution, ``actif``) vit en base.

Garanties :
- une échéance échue dépose UNE tâche, quel que soit le retard (pas de rafale au redémarrage) ; la prochaine
  échéance est calculée depuis MAINTENANT, pas depuis l'ancienne ;
- l'avance de ``prochaine_echeance`` est un ``UPDATE … WHERE prochaine_echeance = :ancienne`` (``rowcount == 1``)
  dans la même transaction que le dépôt : deux planificateurs ne déposent qu'une tâche par échéance ;
- rien n'est perdu sans trace : un retard d'au moins une échéance entière écrit ``jobs.schedule.missed`` ; une
  échéance absorbée par une tâche encore active écrit ``jobs.schedule.merged`` (clé de dédoublonnage sans échéance :
  les tâches périodiques ne s'accumulent pas si l'exécution est plus lente que la récurrence) ;
- ``sync`` n'efface rien et ne réactive pas une planification que l'exploitation a désactivée.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import (
    PLANIFICATION_PORTEES,
    Entreprise,
    JournalControle,
    Planification,
)
from vorpal.plateforme.jobs.queue import TaskQueue, _rowcount
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now


@dataclass(frozen=True)
class Schedule:
    """Récurrence : toutes les ``every``, ou chaque jour à ``daily_at`` (UTC). Exactement l'une des deux."""

    every: timedelta | None = None
    daily_at: time | None = None

    def __post_init__(self) -> None:
        if (self.every is None) == (self.daily_at is None):
            raise ValidationError("Une récurrence est soit un intervalle, soit une heure quotidienne.", code="invalid_schedule")
        if self.every is not None and self.every <= timedelta(0):
            raise ValidationError("L'intervalle d'une récurrence doit être positif.", code="invalid_schedule")

    def next_after(self, now: datetime) -> datetime:
        if self.every is not None:
            return now + self.every
        assert self.daily_at is not None
        candidate = datetime.combine(now.date(), self.daily_at.replace(tzinfo=None), tzinfo=UTC)
        return candidate if candidate > now else candidate + timedelta(days=1)

    @property
    def columns(self) -> dict[str, Any]:
        if self.every is not None:
            return {"intervalle_secondes": int(self.every.total_seconds()), "heure_utc": None}
        assert self.daily_at is not None
        return {"intervalle_secondes": None, "heure_utc": self.daily_at.strftime("%H:%M")}

    @classmethod
    def from_columns(cls, seconds: int | None, hhmm: str | None) -> Schedule:
        if seconds is not None:
            return cls(every=timedelta(seconds=seconds))
        assert hhmm is not None
        return cls(daily_at=time(int(hhmm[:2]), int(hhmm[3:])))


@dataclass(frozen=True)
class ScheduleDefinition:
    nom: str
    type_tache: str
    portee: str  # "plateforme" : une tâche ; "par_entreprise" : une tâche par entreprise active et provisionnée
    schedule: Schedule

    def __post_init__(self) -> None:
        if self.portee not in PLANIFICATION_PORTEES:
            raise ValidationError(f"Portée de planification inconnue : {self.portee!r}.", code="invalid_schedule")


@dataclass(frozen=True)
class TickReport:
    nom: str
    echeance: datetime
    deposited: int  # tâches créées
    merged: int  # dépôts absorbés par une tâche encore active


class Scheduler:
    def __init__(self, control: Engine, queue: TaskQueue, *, clock: Clock = utc_now) -> None:
        self._control = control
        self._queue = queue
        self._clock = clock

    def _now(self) -> datetime:
        return as_utc(self._clock())

    def sync(self, definitions: list[ScheduleDefinition]) -> None:
        """Aligne les planifications sur les définitions du code (création, type, portée, récurrence)."""
        now = self._now()
        with Session(self._control) as db:
            for d in definitions:
                row = db.get(Planification, d.nom)
                if row is None:
                    db.add(
                        Planification(
                            nom=d.nom, type_tache=d.type_tache, portee=d.portee,
                            prochaine_echeance=d.schedule.next_after(now), actif=True, **d.schedule.columns,
                        )
                    )  # fmt: skip
                    continue
                row.type_tache, row.portee = d.type_tache, d.portee
                if (row.intervalle_secondes, row.heure_utc) != tuple(d.schedule.columns.values()):
                    for key, value in d.schedule.columns.items():
                        setattr(row, key, value)
                    row.prochaine_echeance = d.schedule.next_after(now)  # la récurrence a changé
            db.commit()

    def tick(self) -> list[TickReport]:
        """Dépose les tâches des échéances échues. Sûr à appeler souvent et depuis plusieurs processus."""
        now = self._now()
        with Session(self._control) as db:
            names = list(
                db.execute(
                    select(Planification.nom)
                    .where(Planification.actif.is_(True), Planification.prochaine_echeance <= now)
                    .order_by(Planification.prochaine_echeance, Planification.nom)
                ).scalars()
            )
        reports = [self._run_one(name, now) for name in names]
        return [r for r in reports if r is not None]

    def _run_one(self, nom: str, now: datetime) -> TickReport | None:
        with Session(self._control) as db:
            row = db.get(Planification, nom)
            if row is None or not row.actif or as_utc(row.prochaine_echeance) > now:
                return None
            raw_due, due = row.prochaine_echeance, as_utc(row.prochaine_echeance)
            schedule = Schedule.from_columns(row.intervalle_secondes, row.heure_utc)
            task_type, scope = row.type_tache, row.portee
            advanced = db.execute(
                update(Planification)
                .where(Planification.nom == nom, Planification.prochaine_echeance == raw_due, Planification.actif.is_(True))
                .values(prochaine_echeance=schedule.next_after(now), derniere_execution=now),
                execution_options={"synchronize_session": False},
            )
            if _rowcount(advanced) != 1:
                db.rollback()
                return None  # un autre planificateur a pris cette échéance
            try:
                deposited, merged = self._deposit(db, nom, task_type, scope, due, now, schedule)
                db.commit()
            except IntegrityError:
                db.rollback()  # course perdue sur la clé de dédoublonnage : l'autre planificateur a déposé
                return None
            return TickReport(nom, due, deposited, merged)

    def _deposit(
        self, db: Session, nom: str, task_type: str, scope: str, due: datetime, now: datetime, schedule: Schedule
    ) -> tuple[int, int]:
        if schedule.next_after(due) <= now:  # au moins une échéance entière manquée, fusionnée en une seule
            db.add(
                JournalControle(
                    acteur_id=None, entreprise_id=None, action="jobs.schedule.missed",
                    details={"nom": nom, "echeance": due.isoformat(), "retard_secondes": int((now - due).total_seconds())},
                )
            )  # fmt: skip
        if scope == "par_entreprise":
            targets: list[str | None] = list(
                db.execute(
                    select(Entreprise.id)
                    .where(Entreprise.statut == "active", Entreprise.etat_provisionnement == "termine")
                    .order_by(Entreprise.slug)
                ).scalars()
            )
        else:
            targets = [None]
        deposited = merged = 0
        for entreprise_id in targets:
            made = self._queue.enqueue_in(
                db, task_type, entreprise_id=entreprise_id, dedup_key=f"sched:{nom}:{entreprise_id or '-'}"
            )
            if made.created:
                deposited += 1
            else:
                merged += 1
                db.add(
                    JournalControle(
                        acteur_id=None, entreprise_id=entreprise_id, action="jobs.schedule.merged",
                        details={"nom": nom, "echeance": due.isoformat(), "task_id": made.task.id},
                    )
                )  # fmt: skip
        return deposited, merged
