"""Worker (G2) : boucle de réservation, bail renouvelé par pulsation, exécution, arrêt propre.

Une tâche à la fois par worker (VPS modeste). Plusieurs workers peuvent tourner : la file garantit qu'une tâche
n'est réservée que par un seul. Un worker tué (``kill -9``) laisse une tâche ``en_cours`` dont le bail expire : un
autre worker la reprend (``claim``), sans perte.

Arrêt propre : ``stop`` (signal SIGTERM/SIGINT posé par la CLI) empêche de réserver une nouvelle tâche ; une tâche
en cours qui appelle ``check_stop()`` est RENDUE à la file sans compter l'essai ; les autres finissent. Un
gestionnaire qui ne coopère pas est protégé par le bail (repris s'il est tué).
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import uuid
from datetime import timedelta

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    TaskError,
    TaskInterrupted,
    TenantEngines,
)
from vorpal.plateforme.jobs.queue import FailOutcome, Task, TaskQueue
from vorpal.plateforme.jobs.scheduler import Scheduler
from vorpal.plateforme.security.clock import Clock, utc_now
from vorpal.plateforme.settings import ChangesSettings, JobsSettings
from vorpal.plateforme.tenancy.maintenance import in_maintenance

log = logging.getLogger("vorpal.jobs")

MAINTENANCE_DELAY = timedelta(seconds=60)  # C4 : report d'une tâche d'entreprise en maintenance


class Heartbeat:
    """Renouvelle le bail d'une tâche. ``beat`` est déterministe (testé sans attente) ; ``start`` le répète."""

    def __init__(self, queue: TaskQueue, task_id: str, worker_id: str, lease: timedelta, interval: timedelta) -> None:
        self._queue, self._task_id, self._worker_id = queue, task_id, worker_id
        self._lease, self._interval = lease, interval
        self._lost = False
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def lost(self) -> bool:
        return self._lost

    def beat(self) -> bool:
        if self._lost:
            return False
        if not self._queue.renew(self._task_id, self._worker_id, lease=self._lease):
            self._lost = True  # perdu pour de bon : un autre worker a repris la tâche
            return False
        return True

    def _loop(self) -> None:
        while not self._stopped.wait(self._interval.total_seconds()):
            try:
                self.beat()
            except Exception:
                log.warning("pulsation échouée pour la tâche %s", self._task_id, exc_info=False)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name=f"heartbeat-{self._task_id[:8]}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


class Worker:
    def __init__(
        self,
        *,
        control: Engine,
        queue: TaskQueue,
        registry: HandlerRegistry,
        tenants: TenantEngines | None,
        settings: JobsSettings,
        clock: Clock = utc_now,
        scheduler: Scheduler | None = None,
        stop: threading.Event | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._control, self._queue, self._registry = control, queue, registry
        self._tenants, self._settings, self._clock = tenants, settings, clock
        self._scheduler = scheduler
        self._stop = stop or threading.Event()
        self._changes = ChangesSettings.from_environ()  # échoue au démarrage si la configuration est invalide
        self.worker_id = worker_id or f"{socket.gethostname()[:60]}:{os.getpid()}:{uuid.uuid4().hex[:6]}"

    def run(self, *, until_idle: bool = False) -> int:
        """Boucle jusqu'à l'arrêt (ou, avec ``until_idle``, jusqu'à ce qu'il n'y ait plus rien d'échu). Renvoie le nombre de tâches exécutées."""
        executed = 0
        while not self._stop.is_set():
            if self._scheduler is not None:
                self._scheduler.tick()
            if self.run_once():
                executed += 1
                continue
            if until_idle:
                break
            self._stop.wait(self._settings.poll.total_seconds())
        return executed

    def run_once(self) -> bool:
        """Réserve et exécute UNE tâche. ``False`` : rien à faire, arrêt demandé, ou tâche rendue à la file."""
        while not self._stop.is_set():
            task = self._queue.claim(self.worker_id, lease=self._settings.lease)
            if task is None:
                break
            if not self._in_maintenance(task):
                return self._execute(task)
            # C4 : reportée (la suivante est prise tout de suite, les autres entreprises n'attendent pas).
            self._queue.postpone(task.id, self.worker_id, delay=MAINTENANCE_DELAY)
            log.info("tâche %s (%s) reportée : entreprise en maintenance", task.id, task.type)
        return False

    def _in_maintenance(self, task: Task) -> bool:
        if task.entreprise_id is None:
            return False
        with Session(self._control) as db:
            return in_maintenance(db, task.entreprise_id)

    def _execute(self, task: Task) -> bool:
        handler = self._registry.get(task.type)
        if handler is None:
            self._fail(task, f"Aucun gestionnaire pour le type de tâche {task.type!r}.", retryable=False)
            return True
        heartbeat = Heartbeat(self._queue, task.id, self.worker_id, self._settings.lease, self._settings.heartbeat)
        ctx = JobContext(
            task=task, control=self._control, clock=self._clock, tenants=self._tenants, settings=self._settings,
            changes=self._changes, stop=self._stop.is_set, lease_lost=lambda: heartbeat.lost,
        )  # fmt: skip
        heartbeat.start()
        try:
            summary = handler(ctx)
        except TaskInterrupted:
            self._queue.release(task.id, self.worker_id)
            log.info("tâche %s (%s) rendue à la file : arrêt demandé", task.id, task.type)
            return False
        except TaskError as exc:
            self._fail(task, f"{type(exc).__name__}: {exc}", retryable=exc.retryable)
        except Exception as exc:
            self._fail(task, f"{type(exc).__name__}: {exc}", retryable=True)
        else:
            if self._queue.complete(task.id, self.worker_id):
                log.info("tâche %s (%s) terminée %s", task.id, task.type, dict(summary or {}))
            else:  # bail perdu pendant l'exécution : la tâche a été reprise ailleurs (gestionnaires idempotents)
                log.warning("tâche %s (%s) : bail perdu, résultat ignoré", task.id, task.type)
        finally:
            heartbeat.stop()
        return True

    def _fail(self, task: Task, message: str, *, retryable: bool) -> None:
        outcome = self._queue.fail(task.id, self.worker_id, message, retryable=retryable)
        if outcome is FailOutcome.LOST:
            log.warning("tâche %s (%s) : échec ignoré, bail perdu", task.id, task.type)
