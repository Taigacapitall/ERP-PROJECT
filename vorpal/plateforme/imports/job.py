"""Tâche G2 ``imports.execute`` (H4, ADR-053) : idempotente, un seul exécutant par lot, droits revérifiés.

L'entreprise vient de la LIGNE de la tâche (R5) ; le ``payload`` ne porte que l'identifiant du lot.
La Plateforme n'importe aucun module : ils sont chargés par le catalogue, comme dans l'API.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import NotFoundError
from vorpal.core.events import EventBus
from vorpal.core.security import User
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.subscription_guard import SubscriptionGate
from vorpal.plateforme.catalog import CatalogEntry
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.imports import execution, staging
from vorpal.plateforme.imports.executor import execute
from vorpal.plateforme.imports.templates import TEMPLATES
from vorpal.plateforme.imports.writers_port import ImportWriterFactory
from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    TaskError,
    TaskInterrupted,
)
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.rbac import (
    build_authorization,
    core_user,
    is_allowed,
    known_permissions,
)
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.maintenance import in_maintenance
from vorpal.plateforme.tenancy.runtime import RuntimeSettings, TenantContext, TenantRuntime
from vorpal.plateforme.tenancy.strategy import PoolSettings, TenantStrategy

IMPORTS_EXECUTE = "imports.execute"
_log = logging.getLogger("vorpal.plateforme.imports")


def dedup_key(entreprise_id: str, batch_id: str) -> str:
    return f"import:{entreprise_id}:{batch_id}"


def import_runtime(
    control: Engine,
    strategy: TenantStrategy,
    box: SecretBox,
    entries: list[CatalogEntry],
    listeners: Sequence[Callable[[str, EventBus], None]] = (),
) -> TenantRuntime:
    """Une entreprise à la fois, 3 connexions au plus (verrou du lot, journal et service)."""
    settings = RuntimeSettings(
        pool=PoolSettings(pool_size=1, max_overflow=2), max_contexts=1, max_total_connections=3
    )
    return TenantRuntime(control, strategy, box, entries, settings=settings, bus_listeners=listeners)


class _Rights:
    """Relit, avant CHAQUE écriture, ce que la garde de l'API vérifie à chaque requête."""

    def __init__(self, ctx: JobContext, entries: list[CatalogEntry], user_id: str, module: str) -> None:
        self._ctx, self._user_id, self._module = ctx, user_id, module
        self._authz = build_authorization(entries)
        self._known = known_permissions(entries)
        self._gate = SubscriptionGate(clock=ctx.clock)

    def actor(self) -> User:
        entreprise_id = self._ctx.task.entreprise_id
        assert entreprise_id is not None
        with Session(self._ctx.control) as db:
            status = db.scalar(select(Entreprise.statut).where(Entreprise.id == entreprise_id))
            if status != "active":
                raise execution.StopExecution("company_unavailable")
            try:
                self._gate.enforce(db, entreprise_id, "POST")
            except ApiError:
                raise execution.StopExecution("company_unavailable") from None
            user = core_user(db, self._user_id, entreprise_id, self._known)
        needed = ("plateforme.import", f"{self._module}.view", f"{self._module}.create")
        if not user.is_active or not all(is_allowed(self._authz, user, p) for p in needed):
            raise execution.StopExecution("permission_revoked")
        return user

    def in_maintenance(self) -> bool:
        assert self._ctx.task.entreprise_id is not None
        with Session(self._ctx.control) as db:
            return in_maintenance(db, self._ctx.task.entreprise_id)


def _close(
    ctx: JobContext, tenant: TenantContext, batch_id: str, username: str, code: str | None
) -> dict[str, int]:
    counts = execution.journal_counts(tenant.engine, batch_id)
    state = execution.final_state(counts, stopped=code is not None)
    if execution.finish(tenant.engine, batch_id, state, as_utc(ctx.clock()), code):
        tenant.audit.record(
            username, "IMPORT_FINISH", "import_batch", batch_id,
            after={"state": state, "reason": code or "", **{k: str(v) for k, v in counts.items()}},
        )  # fmt: skip
    return counts


def _run(ctx: JobContext, tenant: TenantContext, entries: list[CatalogEntry], batch_id: str) -> dict[str, int]:
    engine = tenant.engine
    with execution.batch_lock(engine, batch_id) as probe:
        if probe is None:
            raise TaskError("Ce lot est déjà en cours d'exécution.", code="import_locked")
        assert callable(probe)
        # Relu SOUS le verrou : un exécutant précédent a pu terminer le lot.
        batch = staging.get_batch(engine, batch_id, as_utc(ctx.clock()))
        run = execution.get_execution(engine, batch_id)
        if batch is None or run is None or batch.state != execution.RUNNING:
            return {"ignored": 1}
        template = TEMPLATES[batch.model]
        rights = _Rights(ctx, entries, run.requested_by, template.module)
        username = run.requested_by
        try:
            actor = rights.actor()
            username = actor.username
            try:
                module: Any = tenant.module(template.module)
            except NotFoundError:
                raise execution.StopExecution("module_unavailable") from None
            factory: ImportWriterFactory = module.import_writer
            writer = factory.bind(actor)
            execution.mark_started(engine, batch_id, as_utc(ctx.clock()))

            def check() -> None:
                ctx.check_stop()
                if ctx.lease_lost() or rights.in_maintenance():
                    raise TaskInterrupted
                probe()
                rights.actor()

            execute(
                batch_id,
                staging.iter_lines(engine, batch_id),
                writer,
                execution.SqlJournal(engine, batch_id, ctx.clock),
                check,
            )
        except execution.StopExecution as stop:
            return _close(ctx, tenant, batch_id, username, stop.code)
        return _close(ctx, tenant, batch_id, username, None)


def register_import_execution(
    registry: HandlerRegistry, runtime: TenantRuntime, entries: list[CatalogEntry]
) -> None:
    def run_import(ctx: JobContext) -> dict[str, int]:
        entreprise_id = ctx.task.entreprise_id
        batch_id = str(ctx.task.payload.get("batch_id", ""))
        if entreprise_id is None or not batch_id:
            raise TaskError("Tâche d'import incomplète.", code="import_task_invalid")
        try:
            with runtime.acquire(entreprise_id) as tenant:
                try:
                    return _run(ctx, tenant, entries, batch_id)
                except (TaskInterrupted, TaskError):
                    raise
                except Exception:
                    if ctx.task.tentatives >= ctx.task.max_tentatives:  # plus de reprise automatique
                        _close(ctx, tenant, batch_id, "systeme", "execution_error")
                    raise
        except (TaskInterrupted, TaskError):
            raise
        except Exception as exc:
            # Jamais le message d'origine : une erreur SQL cite les valeurs du fichier.
            _log.error("Import interrompu (%s).", type(exc).__name__)
            raise TaskError(f"Import interrompu ({type(exc).__name__}).", code="import_failed") from None
        finally:
            runtime.invalidate(entreprise_id)  # connexions rendues, modules et droits relus au prochain lot

    registry.register(IMPORTS_EXECUTE, run_import)
