"""File de tâches PostgreSQL (G2) : dépôt, réservation à bail, fin, échec, relance, tâche morte.

Table ``taches`` de la base de CONTRÔLE (B1, étendue par la migration 0006). Aucune dépendance au worker.

Sémantique : « au moins une fois », jamais deux fois en parallèle.
- Réservation PORTABLE : un candidat est lu (``FOR UPDATE SKIP LOCKED`` sur PostgreSQL, ignoré par SQLite), puis une
  mise à jour CONDITIONNELLE le prend (``rowcount == 1``). La condition d'origine est rejouée dans l'UPDATE : si un
  autre worker a pris la ligne entre-temps, la mise à jour ne touche rien et on passe au candidat suivant.
- Bail : une tâche ``en_cours`` dont ``verrou_jusqu_a`` est dépassé est reprise (worker tué). Fin, échec,
  renouvellement et restitution portent tous ``verrou_par = moi`` : un worker qui a perdu son bail ne peut plus rien écrire.
- Chaque réservation compte un essai (``tentatives``) : une tâche qui fait tomber les workers à répétition meurt à
  ``max_tentatives`` au lieu de boucler.
- Statuts : ceux de ``ck_taches_statut_valide`` (inchangée). ``echouee`` est DÉFINITIF (épuisée, ou erreur permanente) ;
  ``retry`` la remet en file à la main.
- Dates : toujours UTC (``as_utc``), horloge injectable ; SQLite relit les dates sans fuseau.
- Journal : chaque événement anormal (échec, mort, reprise, relance manuelle) est écrit dans ``journal_controle`` dans
  la MÊME transaction que le changement d'état. Les succès ne sont pas journalisés (volume).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import JournalControle, Tache
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now
from vorpal.plateforme.tenancy.changes_ops import scrub

ACTIVE_STATUSES = ("en_attente", "en_cours")
_MAX_CLAIM_TRIES = 10
_SECRET_KEY = re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|private)")


@dataclass(frozen=True)
class RetryPolicy:
    """Délai de relance : ``base`` doublé à chaque essai, plafonné à ``cap``."""

    base: timedelta = timedelta(seconds=30)
    cap: timedelta = timedelta(hours=1)

    def delay(self, attempt: int) -> timedelta:
        seconds = self.base.total_seconds() * 2 ** min(max(attempt, 1) - 1, 30)
        return timedelta(seconds=min(seconds, self.cap.total_seconds()))


@dataclass(frozen=True)
class Task:
    id: str
    type: str
    entreprise_id: str | None
    payload: dict[str, Any]
    statut: str
    tentatives: int
    max_tentatives: int
    verrou_par: str | None
    verrou_jusqu_a: datetime | None
    cle_dedoublonnage: str | None
    planifiee_le: datetime
    erreur: str | None
    termine_le: datetime | None


@dataclass(frozen=True)
class Enqueued:
    task: Task
    created: bool  # False : une tâche active de même clé existait, c'est elle qui est renvoyée


class FailOutcome(StrEnum):
    RETRY = "retry"  # remise en file avec un délai
    DEAD = "dead"  # définitivement échouée
    LOST = "lost"  # le bail n'est plus le nôtre : rien n'a été écrit


@dataclass(frozen=True)
class QueueStats:
    by_status: dict[str, int]
    dead: int
    oldest_pending_seconds: int | None  # ancienneté de la plus vieille tâche échue en attente


def _opt(value: datetime | None) -> datetime | None:
    return None if value is None else as_utc(value)


def _task(row: Tache) -> Task:
    return Task(
        id=row.id, type=row.type, entreprise_id=row.entreprise_id, payload=dict(row.payload or {}),
        statut=row.statut, tentatives=row.tentatives, max_tentatives=row.max_tentatives,
        verrou_par=row.verrou_par, verrou_jusqu_a=_opt(row.verrou_jusqu_a),
        cle_dedoublonnage=row.cle_dedoublonnage, planifiee_le=as_utc(row.planifiee_le), erreur=row.erreur,
        termine_le=_opt(row.termine_le),
    )  # fmt: skip


def _rowcount(result: Any) -> int:
    return int(result.rowcount) if isinstance(result, CursorResult) else 0


def _check_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Le payload est du JSON sans secret : un secret n'a pas sa place dans une file lisible par l'exploitation."""
    try:
        json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Le payload d'une tâche doit être du JSON.", code="invalid_payload") from exc

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if _SECRET_KEY.search(str(key)):
                    raise ValidationError(
                        f"Le payload ne doit contenir aucun secret (clé {key!r}).", code="secret_in_payload"
                    )
                walk(value)
        elif isinstance(node, list | tuple):
            for item in node:
                walk(item)

    walk(payload)
    return dict(payload)


class TaskQueue:
    def __init__(
        self,
        control: Engine,
        *,
        clock: Clock = utc_now,
        retry: RetryPolicy | None = None,
        default_max_attempts: int = 5,
    ) -> None:
        self._control = control
        self._clock = clock
        self._retry = retry or RetryPolicy()
        self._default_max = default_max_attempts

    def _now(self) -> datetime:
        return as_utc(self._clock())

    # -- dépôt ------------------------------------------------------------------------------------------------
    def enqueue_in(
        self,
        db: Session,
        task_type: str,
        *,
        entreprise_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        dedup_key: str | None = None,
        run_at: datetime | None = None,
        max_attempts: int | None = None,
    ) -> Enqueued:
        """Dépose dans la transaction de l'appelant (le planificateur : dépôt et échéance sont atomiques).

        Lève ``IntegrityError`` si une course sur la clé a été perdue (l'appelant décide : ``enqueue`` rend la
        tâche existante, le planificateur abandonne l'échéance)."""
        body = _check_payload(payload or {})
        if dedup_key is not None:
            existing = db.execute(
                select(Tache).where(Tache.cle_dedoublonnage == dedup_key, Tache.statut.in_(ACTIVE_STATUSES))
            ).scalar_one_or_none()
            if existing is not None:
                return Enqueued(_task(existing), False)
        now = self._now()
        row = Tache(
            type=task_type, entreprise_id=entreprise_id, payload=body, statut="en_attente", tentatives=0,
            max_tentatives=max_attempts or self._default_max, cle_dedoublonnage=dedup_key,
            planifiee_le=as_utc(run_at) if run_at is not None else now, cree_le=now, modifie_le=now,
        )  # fmt: skip
        db.add(row)
        db.flush()
        return Enqueued(_task(row), True)

    def enqueue(
        self,
        task_type: str,
        *,
        entreprise_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        dedup_key: str | None = None,
        run_at: datetime | None = None,
        max_attempts: int | None = None,
    ) -> Enqueued:
        with Session(self._control) as db:
            try:
                made = self.enqueue_in(
                    db, task_type, entreprise_id=entreprise_id, payload=payload, dedup_key=dedup_key,
                    run_at=run_at, max_attempts=max_attempts,
                )  # fmt: skip
                db.commit()
            except IntegrityError:
                db.rollback()
                existing = self._active_by_key(db, dedup_key) if dedup_key is not None else None
                if existing is None:
                    raise
                return Enqueued(existing, False)
            return made

    @staticmethod
    def _active_by_key(db: Session, key: str) -> Task | None:
        row = db.execute(
            select(Tache).where(Tache.cle_dedoublonnage == key, Tache.statut.in_(ACTIVE_STATUSES))
        ).scalar_one_or_none()
        return None if row is None else _task(row)

    def get(self, task_id: str) -> Task | None:
        with Session(self._control) as db:
            row = db.get(Tache, task_id)
            return None if row is None else _task(row)

    # -- réservation ------------------------------------------------------------------------------------------
    @staticmethod
    def _claimable(now: datetime) -> Any:
        return or_(
            and_(Tache.statut == "en_attente", Tache.planifiee_le <= now),
            and_(Tache.statut == "en_cours", Tache.verrou_jusqu_a < now),  # bail expiré : worker disparu
        )

    def claim(self, worker_id: str, *, lease: timedelta) -> Task | None:
        """Réserve la tâche échue la plus ancienne pour ``lease``, ou renvoie ``None`` s'il n'y en a pas."""
        for _ in range(_MAX_CLAIM_TRIES):
            now = self._now()
            with Session(self._control) as db:
                candidate = db.execute(
                    select(Tache)
                    .where(self._claimable(now))
                    .order_by(Tache.planifiee_le, Tache.cree_le, Tache.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)  # PostgreSQL ; ignoré par SQLite
                ).scalar_one_or_none()
                if candidate is None:
                    return None
                recovered = candidate.statut == "en_cours"
                if recovered and candidate.tentatives >= candidate.max_tentatives:
                    self._bury_expired(db, candidate, now)  # épuisée par des plantages : on ne la reprend plus
                    continue
                previous_owner = candidate.verrou_par
                taken = db.execute(
                    update(Tache)
                    .where(Tache.id == candidate.id, self._claimable(now))
                    .values(
                        statut="en_cours", verrou_par=worker_id, verrou_jusqu_a=now + lease,
                        tentatives=Tache.tentatives + 1, modifie_le=now,
                    ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
                if _rowcount(taken) != 1:
                    db.rollback()  # un autre worker a pris la ligne entre la lecture et la mise à jour
                    continue
                db.expire_all()
                row = db.get(Tache, candidate.id)
                assert row is not None
                if recovered:
                    self._journal(
                        db, "jobs.task.recovered", row,
                        {"ancien_worker": previous_owner, "nouveau_worker": worker_id},
                    )  # fmt: skip
                db.commit()
                return _task(row)
        return None

    def _bury_expired(self, db: Session, candidate: Tache, now: datetime) -> None:
        message = f"bail expiré après {candidate.tentatives} tentative(s) : le worker a disparu à chaque fois"
        buried = db.execute(
            update(Tache)
            .where(Tache.id == candidate.id, Tache.statut == "en_cours", Tache.verrou_jusqu_a < now)
            .values(
                statut="echouee", verrou_par=None, verrou_jusqu_a=None, termine_le=now, erreur=message, modifie_le=now
            ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
        if _rowcount(buried) == 1:
            db.expire_all()
            self._journal(db, "jobs.task.dead", candidate, {"erreur": message})
        db.commit()

    # -- bail, fin, échec -------------------------------------------------------------------------------------
    def _owned(self, task_id: str, worker_id: str) -> Any:
        return and_(Tache.id == task_id, Tache.statut == "en_cours", Tache.verrou_par == worker_id)

    def renew(self, task_id: str, worker_id: str, *, lease: timedelta) -> bool:
        now = self._now()
        with Session(self._control) as db:
            done = db.execute(
                update(Tache).where(self._owned(task_id, worker_id)).values(verrou_jusqu_a=now + lease, modifie_le=now),
                execution_options={"synchronize_session": False},
            )
            db.commit()
            return _rowcount(done) == 1

    def complete(self, task_id: str, worker_id: str) -> bool:
        now = self._now()
        with Session(self._control) as db:
            done = db.execute(
                update(Tache)
                .where(self._owned(task_id, worker_id))
                .values(
                    statut="terminee", verrou_par=None, verrou_jusqu_a=None, termine_le=now, erreur=None,
                    modifie_le=now,
                ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
            db.commit()
            return _rowcount(done) == 1

    def fail(self, task_id: str, worker_id: str, error: str, *, retryable: bool = True) -> FailOutcome:
        now = self._now()
        message = scrub(error)
        with Session(self._control) as db:
            row = db.get(Tache, task_id)
            if row is None or row.statut != "en_cours" or row.verrou_par != worker_id:
                return FailOutcome.LOST
            dead = not retryable or row.tentatives >= row.max_tentatives
            if dead:
                values: dict[str, Any] = {"statut": "echouee", "termine_le": now}
            else:
                values = {"statut": "en_attente", "planifiee_le": now + self._retry.delay(row.tentatives)}
            done = db.execute(
                update(Tache)
                .where(self._owned(task_id, worker_id))
                .values(verrou_par=None, verrou_jusqu_a=None, erreur=message, modifie_le=now, **values),
                execution_options={"synchronize_session": False},
            )
            if _rowcount(done) != 1:
                db.rollback()
                return FailOutcome.LOST
            details = {"erreur": message, "tentatives": row.tentatives}
            if not dead:
                details["prochaine_tentative"] = values["planifiee_le"].isoformat()
            db.expire_all()
            self._journal(db, "jobs.task.dead" if dead else "jobs.task.failed", row, details)
            db.commit()
            return FailOutcome.DEAD if dead else FailOutcome.RETRY

    def release(self, task_id: str, worker_id: str) -> bool:
        """Rend la tâche (arrêt propre) SANS compter l'essai : elle est reprenable tout de suite."""
        now = self._now()
        with Session(self._control) as db:
            done = db.execute(
                update(Tache)
                .where(self._owned(task_id, worker_id))
                .values(
                    statut="en_attente", verrou_par=None, verrou_jusqu_a=None, modifie_le=now,
                    tentatives=case((Tache.tentatives > 0, Tache.tentatives - 1), else_=0),
                ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
            db.commit()
            return _rowcount(done) == 1

    def postpone(self, task_id: str, worker_id: str, *, delay: timedelta) -> bool:
        """Rend la tâche SANS compter l'essai, reprenable après ``delay`` (C4 : maintenance)."""
        now = self._now()
        with Session(self._control) as db:
            done = db.execute(
                update(Tache)
                .where(self._owned(task_id, worker_id))
                .values(
                    statut="en_attente", verrou_par=None, verrou_jusqu_a=None, modifie_le=now,
                    planifiee_le=now + delay,
                    tentatives=case((Tache.tentatives > 0, Tache.tentatives - 1), else_=0),
                ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
            db.commit()
            return _rowcount(done) == 1

    def retry(self, task_id: str) -> bool:
        """Relance à la main une tâche ``echouee`` (essais remis à zéro). ``False`` si elle n'est pas relançable."""
        now = self._now()
        with Session(self._control) as db:
            row = db.get(Tache, task_id)
            if row is None or row.statut != "echouee":
                return False
            try:
                done = db.execute(
                    update(Tache)
                    .where(Tache.id == task_id, Tache.statut == "echouee")
                    .values(
                        statut="en_attente", tentatives=0, erreur=None, termine_le=None, planifiee_le=now,
                        verrou_par=None, verrou_jusqu_a=None, modifie_le=now,
                    ),
                execution_options={"synchronize_session": False},
            )  # fmt: skip
                if _rowcount(done) != 1:
                    db.rollback()
                    return False
                db.expire_all()
                self._journal(db, "jobs.task.retried", row, {})
                db.commit()
            except IntegrityError as exc:  # une tâche active porte déjà la même clé de dédoublonnage
                db.rollback()
                raise ValidationError(
                    "Une tâche active de même clé existe déjà : relance refusée.", code="task_duplicate_active"
                ) from exc
            return True

    # -- observation et entretien -----------------------------------------------------------------------------
    def stats(self) -> QueueStats:
        now = self._now()
        with Session(self._control) as db:
            counts = {row[0]: int(row[1]) for row in db.execute(select(Tache.statut, func.count()).group_by(Tache.statut))}
            oldest = db.execute(
                select(func.min(Tache.planifiee_le)).where(Tache.statut == "en_attente", Tache.planifiee_le <= now)
            ).scalar_one()
        age = None if oldest is None else int((now - as_utc(oldest)).total_seconds())
        return QueueStats({k: int(v) for k, v in counts.items()}, int(counts.get("echouee", 0)), age)

    def purge_finished(self, *, done_before: datetime, failed_before: datetime, limit: int) -> int:
        """Supprime au plus ``limit`` tâches terminées avant ``done_before`` ou échouées avant ``failed_before``."""
        with Session(self._control) as db:
            ids = (
                db.execute(
                    select(Tache.id)
                    .where(
                        or_(
                            and_(Tache.statut == "terminee", Tache.termine_le < as_utc(done_before)),
                            and_(Tache.statut == "echouee", Tache.termine_le < as_utc(failed_before)),
                        )
                    )
                    .order_by(Tache.termine_le)
                    .limit(limit)
                )
                .scalars()
                .all()
            )
            if not ids:
                return 0
            done = db.execute(delete(Tache).where(Tache.id.in_(ids)),
                execution_options={"synchronize_session": False},
            )
            db.commit()
            return _rowcount(done)

    @staticmethod
    def _journal(db: Session, action: str, row: Tache, extra: Mapping[str, Any]) -> None:
        """Trace dans la même transaction que le changement d'état. JAMAIS de secret (messages déjà passés par scrub)."""
        db.add(
            JournalControle(
                acteur_id=None, entreprise_id=row.entreprise_id, action=action,
                details={"task_id": row.id, "type": row.type, **extra},
            )
        )  # fmt: skip
