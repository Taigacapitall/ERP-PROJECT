"""Contrat entre le worker et les gestionnaires de tâches (G2).

Un gestionnaire est une fonction ``(JobContext) -> résumé | None``. Il reçoit TOUT ce dont il a besoin par le
contexte et n'ouvre jamais rien lui-même : la base de contrôle, l'horloge, les réglages, l'accès aux bases
d'entreprise (``tenant_engine``) et les signaux d'arrêt et de perte de bail. Ajouter un type de tâche (G3
sauvegardes, C7 rappels…) = écrire un gestionnaire et l'enregistrer ; ni la file ni le worker ne changent.

Règles du contrat :
- sémantique « au moins une fois » : un gestionnaire est IDEMPOTENT (il peut être exécuté deux fois) ;
- l'entreprise est celle de la LIGNE de la tâche (``task.entreprise_id``), jamais une valeur du ``payload`` (R5) ;
- aucun secret dans le résumé renvoyé ni dans les messages d'erreur (le worker les passe par ``scrub``) ;
- les traitements longs appellent ``check_stop()`` entre deux lots : l'arrêt propre y rend la tâche.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.engine import Engine

from vorpal.plateforme.jobs.queue import Task
from vorpal.plateforme.security.clock import Clock
from vorpal.plateforme.settings import ChangesSettings, JobsSettings


class TaskError(Exception):
    """Échec d'une tâche. ``retryable`` : la file la relance (délai croissant) ; sinon elle est abandonnée."""

    retryable = True

    def __init__(self, message: str, *, code: str = "task_error") -> None:
        super().__init__(message)
        self.code = code


class PermanentTaskError(TaskError):
    """Échec qu'une relance ne corrigera pas (entreprise suspendue ou inconnue, type sans gestionnaire…)."""

    retryable = False


class TaskInterrupted(Exception):
    """Arrêt demandé pendant la tâche : le worker la RENDRE à la file (sans compter l'essai), ce n'est pas un échec."""


class TenantEngines(Protocol):
    """Accès aux bases d'entreprise. Le worker ouvre un moteur à la fois et le ferme à la sortie du bloc."""

    def open(self, entreprise_id: str) -> AbstractContextManager[Engine]: ...


def _never() -> bool:
    return False


@dataclass(frozen=True)
class JobContext:
    task: Task
    control: Engine
    clock: Clock
    tenants: TenantEngines | None = None
    settings: JobsSettings = field(default_factory=JobsSettings)
    changes: ChangesSettings = field(default_factory=ChangesSettings)
    stop: Callable[[], bool] = _never
    lease_lost: Callable[[], bool] = _never

    def tenant_engine(self) -> AbstractContextManager[Engine]:
        """Moteur de l'entreprise DE LA TÂCHE (colonne ``entreprise_id``), fermé à la sortie du bloc."""
        if self.tenants is None or self.task.entreprise_id is None:
            raise PermanentTaskError(
                "Cette tâche n'est pas rattachée à une entreprise.", code="task_without_company"
            )
        return self.tenants.open(self.task.entreprise_id)

    def check_stop(self) -> None:
        if self.stop():
            raise TaskInterrupted


Handler = Callable[[JobContext], Mapping[str, int] | None]


class HandlerRegistry:
    """Table ``type de tâche -> gestionnaire``. Un type ne s'enregistre qu'une fois (pas d'écrasement silencieux)."""

    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, task_type: str, handler: Handler) -> None:
        if task_type in self._handlers:
            raise ValueError(f"Un gestionnaire existe déjà pour {task_type!r}.")
        self._handlers[task_type] = handler

    def get(self, task_type: str) -> Handler | None:
        return self._handlers.get(task_type)

    def types(self) -> list[str]:
        return sorted(self._handlers)
