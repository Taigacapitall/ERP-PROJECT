"""G2 : file de tâches PostgreSQL sans Redis (file, worker, planificateur). Voir ADR-027."""

from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    PermanentTaskError,
    TaskError,
    TaskInterrupted,
)
from vorpal.plateforme.jobs.queue import FailOutcome, RetryPolicy, Task, TaskQueue
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition, Scheduler
from vorpal.plateforme.jobs.worker import Worker

__all__ = [
    "FailOutcome",
    "HandlerRegistry",
    "JobContext",
    "PermanentTaskError",
    "RetryPolicy",
    "Schedule",
    "ScheduleDefinition",
    "Scheduler",
    "Task",
    "TaskError",
    "TaskInterrupted",
    "TaskQueue",
    "Worker",
]
