"""Gestionnaires intégrés de G2 et leurs planifications par défaut.

Chaque gestionnaire est idempotent (sémantique « au moins une fois »), ne touche que ce que sa tâche désigne et
n'appelle aucun module métier (la Plateforme n'importe que le Core).

- ``idempotency.purge`` (globale) : supprime les clés d'idempotence expirées de TOUTES les entreprises, par lots
  (la table vit dans la base de contrôle ; ``IdempotencyStore`` n'est pas modifié). Les clés valides et les
  réservations en cours (dont ``expire_le`` est futur) restent.
- ``changes.compact`` (une tâche par entreprise) : compactage D7 (``compact_changes``) sur la base de L'entreprise
  de la tâche, avec la rétention de ``ChangesSettings``. Schéma en retard : échec clair et RELANÇABLE (après
  ``scripts/d7_migrate_tenants.py``) ; entreprise suspendue ou inconnue : échec définitif, sans gêner les autres.
- ``jobs.purge`` (globale) : supprime les tâches terminées (7 jours) et échouées (30 jours) après rétention.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select, tuple_
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.db import SchemaMigrationManager
from vorpal.plateforme.audit.changes import compact_changes
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME
from vorpal.plateforme.control.models import CleIdempotence
from vorpal.plateforme.imports import staging as import_staging
from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext, TaskError
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.settings import JobsSettings

IDEMPOTENCY_PURGE = "idempotency.purge"
CHANGES_COMPACT = "changes.compact"
TASKS_PURGE = "jobs.purge"
IMPORTS_PURGE = "imports.purge"


def purge_idempotency_keys(ctx: JobContext) -> dict[str, int]:
    now = as_utc(ctx.clock())
    batch = ctx.settings.batch_size
    removed = batches = 0
    while True:
        ctx.check_stop()  # jamais de lot commencé après la demande d'arrêt
        expired = select(CleIdempotence.entreprise_id, CleIdempotence.cle).where(CleIdempotence.expire_le < now).limit(batch)
        with Session(ctx.control) as db:
            done = db.execute(
                delete(CleIdempotence).where(tuple_(CleIdempotence.entreprise_id, CleIdempotence.cle).in_(expired)),
                execution_options={"synchronize_session": False},
            )
            db.commit()
            count = int(getattr(done, "rowcount", 0) or 0)
        if count == 0:
            break
        removed, batches = removed + count, batches + 1
        if count < batch:
            break
    return {"supprimees": removed, "lots": batches}


def _schema_version(engine: Engine) -> int:
    try:
        return SchemaMigrationManager(engine).get_version(MODULE_NAME)
    except Exception:
        return 0


def compact_company_changes(ctx: JobContext) -> dict[str, int]:
    with ctx.tenant_engine() as engine:
        version = _schema_version(engine)
        if version < LATEST_TENANT_VERSION:
            raise TaskError(
                f"Schéma Plateforme de l'entreprise en retard (v{version}, attendu v{LATEST_TENANT_VERSION}) : "
                "exécuter scripts/d7_migrate_tenants.py puis relancer la tâche.",
                code="tenant_schema_outdated",
            )
        report = compact_changes(engine, retention=timedelta(days=ctx.changes.tombstone_retention_days))
    return {"superseded": report.superseded_removed, "purged": report.entities_purged}


def purge_finished_tasks(ctx: JobContext) -> dict[str, int]:
    queue = TaskQueue(ctx.control, clock=ctx.clock)
    now = as_utc(ctx.clock())
    total = 0
    while True:
        ctx.check_stop()
        count = queue.purge_finished(
            done_before=now - ctx.settings.done_retention,
            failed_before=now - ctx.settings.failed_retention,
            limit=ctx.settings.batch_size,
        )
        total += count
        if count < ctx.settings.batch_size:
            return {"supprimees": total}


def purge_import_batches(ctx: JobContext) -> dict[str, int]:
    """H3 : expiration et effacement des lots d'import de l'entreprise de la tâche."""
    with ctx.tenant_engine() as engine:
        version = _schema_version(engine)
        if version < LATEST_TENANT_VERSION:
            raise TaskError(
                f"Schéma Plateforme de l'entreprise en retard (v{version}, attendu v{LATEST_TENANT_VERSION}) : "
                "exécuter la migration des entreprises puis relancer la tâche.",
                code="tenant_schema_outdated",
            )
        return import_staging.purge(engine, as_utc(ctx.clock()))


def default_registry() -> HandlerRegistry:
    registry = HandlerRegistry()
    registry.register(IDEMPOTENCY_PURGE, purge_idempotency_keys)
    registry.register(CHANGES_COMPACT, compact_company_changes)
    registry.register(TASKS_PURGE, purge_finished_tasks)
    registry.register(IMPORTS_PURGE, purge_import_batches)
    return registry


def default_schedules(settings: JobsSettings) -> list[ScheduleDefinition]:
    return [
        ScheduleDefinition(IDEMPOTENCY_PURGE, IDEMPOTENCY_PURGE, "plateforme", Schedule(every=settings.idempotency_purge_every)),
        ScheduleDefinition(CHANGES_COMPACT, CHANGES_COMPACT, "par_entreprise", Schedule(daily_at=settings.compact_at)),
        ScheduleDefinition(TASKS_PURGE, TASKS_PURGE, "plateforme", Schedule(daily_at=settings.task_purge_at)),
        ScheduleDefinition(IMPORTS_PURGE, IMPORTS_PURGE, "par_entreprise", Schedule(daily_at=settings.task_purge_at)),
    ]
