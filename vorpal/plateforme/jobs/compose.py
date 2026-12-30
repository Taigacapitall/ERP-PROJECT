"""Composition du worker (G2) : réglages, bases, clés, registre, planificateur. Indépendante de ``api/bootstrap.py``.

Le worker n'a PAS de ``TenantRuntime`` : un second runtime dans un autre processus ajouterait ses propres contextes
(jusqu'à 6 x 6 connexions) à ceux de l'API et dépasserait le plafond de 40 connexions et la limite de 6 du rôle de chaque
entreprise. Il ouvre à la place UN moteur d'entreprise à la fois (``strategy.connect`` : sans pool, une connexion à la
fois), le ferme à la fin de la tâche, et n'exécute qu'une tâche à la fois.

Exception H4 : ``imports.execute`` ouvre un ``TenantRuntime`` d'UNE entreprise (3 connexions au plus), libéré à la
fin de la tâche, pour écrire par les services des modules. Aucune migration.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.backup.jobs import register_backup, register_verification
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.jobs import projection_trigger, register_dashboard
from vorpal.plateforme.dashboard.reconcile import register_reconcile
from vorpal.plateforme.imports.job import import_runtime, register_import_execution
from vorpal.plateforme.jobs.context import HandlerRegistry, PermanentTaskError, TaskError
from vorpal.plateforme.jobs.handlers import default_registry, default_schedules
from vorpal.plateforme.jobs.queue import RetryPolicy, TaskQueue
from vorpal.plateforme.jobs.scheduler import Scheduler
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.settings import JobsSettings
from vorpal.plateforme.tenancy.changes_ops import scrub
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy, TenantStrategy


class StrategyTenantEngines:
    """``TenantEngines`` : moteur éphémère (sans pool) de l'entreprise, rôle dédié, fermé à la sortie du bloc."""

    def __init__(self, control: Engine, strategy: TenantStrategy, box: SecretBox) -> None:
        self._control = control
        self._strategy = strategy
        self._box = box

    @contextmanager
    def open(self, entreprise_id: str) -> Iterator[Engine]:
        with Session(self._control) as db:
            found = db.execute(
                select(
                    Entreprise.statut, Entreprise.etat_provisionnement, Entreprise.nom_base,
                    Entreprise.identifiants_chiffres,
                ).where(Entreprise.id == entreprise_id)
            ).one_or_none()  # fmt: skip
        if found is None:
            raise PermanentTaskError("Entreprise inconnue.", code="company_not_found")
        if found.statut != "active":
            raise PermanentTaskError(f"Entreprise {found.statut} : tâche abandonnée.", code="company_not_active")
        if found.etat_provisionnement != "termine":
            raise PermanentTaskError(
                f"provisionnement non terminé ({found.etat_provisionnement}).", code="company_not_provisioned"
            )
        if not found.nom_base or not found.identifiants_chiffres:
            raise PermanentTaskError("base ou identifiants absents.", code="company_not_provisioned")
        try:
            password = self._box.decrypt_text(found.identifiants_chiffres, credentials_context(entreprise_id))
            engine = self._strategy.connect(found.nom_base, password)
        except Exception as exc:
            raise TaskError(scrub(f"Base de l'entreprise inaccessible : {exc}"), code="tenant_unreachable") from None
        try:
            yield engine
        finally:
            engine.dispose()


@dataclass
class JobsServices:
    control: Engine
    settings: JobsSettings
    queue: TaskQueue
    scheduler: Scheduler
    registry: HandlerRegistry
    tenants: StrategyTenantEngines

    def close(self) -> None:
        self.control.dispose()


def build_services(env: Mapping[str, str]) -> JobsServices:
    settings = JobsSettings.from_environ(env)
    box = SecretBox(KeyRing.from_environment(env))
    strategy = PostgresDedicatedStrategy(require_setting(env, ADMIN_URL_VARIABLE))
    registry = default_registry()
    register_dashboard(registry, default_projectors())  # F1
    register_reconcile(registry, default_projectors())  # F4
    register_backup(registry, env, require_setting(env, ADMIN_URL_VARIABLE), box)  # G3
    register_verification(registry, env, require_setting(env, ADMIN_URL_VARIABLE), box)  # G4
    # Base de contrôle : thread principal + pulsation (+ 1 de débordement), jamais davantage.
    control = create_engine(
        normalize_database_url(require_setting(env, CONTROL_URL_VARIABLE)),
        pool_size=2, max_overflow=1, pool_pre_ping=True,
    )  # fmt: skip
    queue = TaskQueue(
        control, retry=RetryPolicy(settings.retry_base, settings.retry_cap), default_max_attempts=settings.max_attempts
    )
    # H4 : seul gestionnaire qui charge des modules (écriture par leurs services).
    entries = load_catalog()
    listeners = (projection_trigger(queue),) if len(default_projectors()) else ()
    register_import_execution(
        registry, import_runtime(control, strategy, box, entries, listeners), entries
    )
    return JobsServices(
        control, settings, queue, Scheduler(control, queue), registry, StrategyTenantEngines(control, strategy, box)
    )


__all__ = ["JobsServices", "StrategyTenantEngines", "build_services", "default_schedules"]
