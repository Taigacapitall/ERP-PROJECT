"""Tâches G2 de la projection, rapport de retard (métriques G5) et déclencheur sur le bus."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from vorpal.core.db import SchemaMigrationManager
from vorpal.core.events import Event, EventBus
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME
from vorpal.plateforme.control.models import Entreprise, ProjectionEtat
from vorpal.plateforme.dashboard.contract import ProjectorRegistry
from vorpal.plateforme.dashboard.projector import ProjectionRunner, ProjectorStatus
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext, TaskError
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition
from vorpal.plateforme.security.clock import as_utc

_log = logging.getLogger("vorpal.plateforme.dashboard")

DASHBOARD_PROJECT = "dashboard.project"
DASHBOARD_REBUILD = "dashboard.rebuild"
#: Filet de sécurité : le bus déclenche plus tôt, mais il peut perdre un signal.
PROJECT_EVERY = timedelta(minutes=5)


def dashboard_schedules(projectors: ProjectorRegistry) -> list[ScheduleDefinition]:
    if not len(projectors):
        return []
    return [ScheduleDefinition(DASHBOARD_PROJECT, DASHBOARD_PROJECT, "par_entreprise", Schedule(every=PROJECT_EVERY))]


def _report(ctx: JobContext, status: ProjectorStatus, failed: bool) -> None:
    company = ctx.task.entreprise_id
    with Session(ctx.control) as db:
        db.execute(
            delete(ProjectionEtat).where(
                ProjectionEtat.entreprise_id == company, ProjectionEtat.projecteur == status.name
            )
        )
        db.add(
            ProjectionEtat(
                entreprise_id=company, projecteur=status.name, retard=status.lag, rejets=status.rejects,
                en_erreur=failed, mesure_le=as_utc(ctx.clock()),
            )
        )
        db.commit()


def _execute(ctx: JobContext, projectors: ProjectorRegistry, *, rebuild: bool) -> dict[str, int]:
    wanted = ctx.task.payload.get("projecteur")
    selected = [p for p in projectors if wanted in (None, p.name)]
    if wanted is not None and not selected:
        raise TaskError(f"Projecteur inconnu : {wanted!r}.", code="unknown_projector")
    if not selected:
        return {"projecteurs": 0}
    with Session(ctx.control) as db:
        maintenance = db.execute(
            select(Entreprise.maintenance).where(Entreprise.id == ctx.task.entreprise_id)
        ).scalar_one_or_none()
    if maintenance:  # base en cours de migration : la prochaine échéance rattrapera
        if rebuild:
            raise TaskError("Entreprise en maintenance : reconstruction reportée.", code="company_maintenance")
        return {"maintenance": 1}
    total = rejects = 0
    failures: list[str] = []
    with ctx.tenant_engine() as engine:
        try:
            version = SchemaMigrationManager(engine).get_version(MODULE_NAME)
        except Exception:
            version = 0
        if version < LATEST_TENANT_VERSION:
            raise TaskError(
                f"Schéma Plateforme en retard (v{version}) : lancer la migration des entreprises.",
                code="tenant_schema_outdated",
            )
        for projector in selected:
            ctx.check_stop()
            runner = ProjectionRunner(engine, projector, clock=ctx.clock, check=ctx.check_stop)
            try:
                total += runner.rebuild() if rebuild else runner.run().processed
                if rebuild:
                    runner.run()
            except Exception as exc:
                if type(exc).__name__ == "TaskInterrupted":
                    raise
                failures.append(f"{projector.name} ({type(exc).__name__})")
                _log.error("Projection %s en échec.", projector.name, exc_info=exc)
            status = runner.status()
            rejects += status.rejects
            _report(ctx, status, bool(failures) and failures[-1].startswith(projector.name))
    if failures:  # un projecteur en panne n'empêche pas les autres ; la file relance
        raise TaskError("Projection en échec : " + ", ".join(failures), code="projection_failed")
    return {"projecteurs": len(selected), "traitees": total, "rejets": rejects}


def register_dashboard(registry: HandlerRegistry, projectors: ProjectorRegistry) -> None:
    registry.register(DASHBOARD_PROJECT, lambda ctx: _execute(ctx, projectors, rebuild=False))
    registry.register(DASHBOARD_REBUILD, lambda ctx: _execute(ctx, projectors, rebuild=True))


def request_projection(queue: TaskQueue, entreprise_id: str) -> None:
    queue.enqueue(DASHBOARD_PROJECT, entreprise_id=entreprise_id, dedup_key=f"dashboard:{entreprise_id}")


def projection_trigger(queue: TaskQueue) -> Callable[[str, EventBus], None]:
    """Écouteur pour ``TenantRuntime(bus_listeners=...)`` : tout événement métier demande une projection."""

    def attach(entreprise_id: str, bus: EventBus) -> None:
        def on_event(event: Event) -> None:
            if event.type.startswith("event."):
                return
            try:
                request_projection(queue, entreprise_id)
            except Exception:  # jamais bloquant : la planification rattrapera
                _log.warning("Projection non demandée pour une entreprise.", exc_info=True)

        bus.subscribe("*", on_event)

    return attach


@dataclass(frozen=True)
class ProjectionSummary:
    lag: int
    rejects: int
    failing: int
    oldest_measure_seconds: int


def projection_summary(db: Session, now: datetime) -> ProjectionSummary:
    """Totaux pour ``/metrics`` (entreprises actives), sans étiquette par entreprise."""
    rows = db.execute(
        select(ProjectionEtat)
        .join(Entreprise, Entreprise.id == ProjectionEtat.entreprise_id)
        .where(Entreprise.statut == "active")
    ).scalars().all()
    ages = [(as_utc(now) - as_utc(r.mesure_le)).total_seconds() for r in rows]
    return ProjectionSummary(
        lag=sum(r.retard for r in rows),
        rejects=sum(r.rejets for r in rows),
        failing=len({r.entreprise_id for r in rows if r.en_erreur}),
        oldest_measure_seconds=int(max(ages, default=0)),
    )
