"""Tâche de sauvegarde quotidienne (file G2)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import time, timedelta

from vorpal.core.errors import VorpalError
from vorpal.plateforme.backup.pg import PgToolError
from vorpal.plateforme.backup.restore import RestoreError, RestoreService
from vorpal.plateforme.backup.service import BackupBusyError, BackupError, BackupService
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    PermanentTaskError,
    TaskError,
)
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition
from vorpal.plateforme.security.secrets import SecretBox

BACKUP_COMPANY = "backup.company"
VERIFY_COMPANY = "backup.verify"
DEFAULT_VERIFY_DAYS = 7


def register_backup(
    registry: HandlerRegistry, env: Mapping[str, str], admin_url: str, box: SecretBox,
    *, factory: Callable[..., BackupService] = BackupService,
) -> None:  # fmt: skip
    def handler(ctx: JobContext) -> dict[str, int]:
        if ctx.task.entreprise_id is None:
            raise PermanentTaskError("Tâche sans entreprise.", code="task_without_company")
        try:
            service = factory(ctx.control, admin_url, box, BackupSettings.from_environ(env), clock=ctx.clock)
            done = service.run_scheduled(ctx.task.entreprise_id)
        except BackupBusyError as exc:
            raise TaskError(str(exc), code="backup_busy") from None
        except (BackupError, VorpalError) as exc:
            raise TaskError(str(exc), code="backup_failed") from None
        return {"sauvegardes": 0, "octets": 0} if done is None else {"sauvegardes": 1, "octets": done.size}

    registry.register(BACKUP_COMPANY, handler)


def backup_schedules() -> list[ScheduleDefinition]:
    return [ScheduleDefinition(BACKUP_COMPANY, BACKUP_COMPANY, "par_entreprise", Schedule(daily_at=time(1, 0)))]


def register_verification(
    registry: HandlerRegistry, env: Mapping[str, str], admin_url: str, box: SecretBox
) -> None:
    """G4 : vérification périodique. La RESTAURATION n'est jamais une tâche planifiée."""

    def handler(ctx: JobContext) -> dict[str, int]:
        if ctx.task.entreprise_id is None:
            raise PermanentTaskError("Tâche sans entreprise.", code="task_without_company")
        try:
            raw = env.get("VORPAL_BACKUP_VERIFY_EVERY_DAYS", "").strip()
            days = int(raw) if raw else DEFAULT_VERIFY_DAYS
            backups = BackupService(ctx.control, admin_url, box, BackupSettings.from_environ(env), clock=ctx.clock)
            service = RestoreService(
                ctx.control, admin_url, box, backups,
                pg_restore=env.get("VORPAL_PG_RESTORE", "").strip() or "pg_restore", clock=ctx.clock,
            )  # fmt: skip
            report = service.verify_due(ctx.task.entreprise_id, timedelta(days=days))
        except BackupBusyError as exc:
            raise TaskError(str(exc), code="backup_busy") from None
        except (RestoreError, BackupError, PgToolError, VorpalError, ValueError) as exc:
            raise TaskError(str(exc), code="backup_verify_failed") from None
        if report is not None and not report.ok:
            raise TaskError(report.failures(), code="backup_verify_failed")
        return {"verifications": 0 if report is None else 1}

    registry.register(VERIFY_COMPANY, handler)


def verification_schedules() -> list[ScheduleDefinition]:
    # Passage quotidien après la sauvegarde de 01:00 ; ne vérifie que si la dernière date de N jours.
    return [ScheduleDefinition(VERIFY_COMPANY, VERIFY_COMPANY, "par_entreprise", Schedule(daily_at=time(3, 0)))]
