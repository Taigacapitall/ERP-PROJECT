"""Métriques Prometheus (G5) et route ``GET /metrics``.

Aucune étiquette par entreprise ni par utilisateur : la cardinalité reste bornée et la liste des
clients n'apparaît nulle part. Les compteurs sont propres à UN processus.
"""

from __future__ import annotations

import hmac
import logging
import shutil
from collections.abc import Iterator

from fastapi import APIRouter, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    ProcessCollector,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy.orm import Session
from starlette.datastructures import State

from vorpal.plateforme.api.errors import problem_response
from vorpal.plateforme.backup.policy import stale_companies
from vorpal.plateforme.backup.verification import failed_verifications
from vorpal.plateforme.control.models import TACHE_STATUTS
from vorpal.plateforme.dashboard.jobs import projection_summary
from vorpal.plateforme.dashboard.reconcile import reconcile_summary
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.security.clock import utc_now

_log = logging.getLogger("vorpal.observability")

HTTP_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})


class _StateCollector(Collector):
    """Valeurs lues au moment de la collecte ; une source en panne n'empêche pas les autres."""

    def __init__(self, state: State, disk_path: str) -> None:
        self._state = state
        self._disk_path = disk_path

    def describe(self) -> list[Metric]:
        return []

    def collect(self) -> Iterator[Metric]:
        errors = GaugeMetricFamily("vorpal_scrape_errors", "Sources illisibles à cette collecte", labels=["source"])
        for source, read in (("tenants", self._tenants), ("jobs", self._jobs), ("disk", self._disk), ("backup", self._backup), ("projection", self._projection), ("reconcile", self._reconcile)):
            try:
                metrics = list(read())
            except Exception as exc:
                _log.warning("Métriques : source %s illisible (%s).", source, type(exc).__name__)
                errors.add_metric([source], 1)
                continue
            errors.add_metric([source], 0)
            yield from metrics
        yield errors

    def _tenants(self) -> Iterator[Metric]:
        services = getattr(self._state, "services", None)
        if services is None:
            return
        stats = services.runtime.stats()
        family = GaugeMetricFamily("vorpal_tenant_contexts", "Contextes d'entreprise", labels=["state"])
        family.add_metric(["live"], stats.live)
        family.add_metric(["in_use"], stats.in_use)
        family.add_metric(["loading"], stats.loading)
        yield family

    def _jobs(self) -> Iterator[Metric]:
        services = getattr(self._state, "services", None)
        if services is None:
            return
        stats = TaskQueue(services.control_engine).stats()
        family = GaugeMetricFamily("vorpal_jobs", "Tâches par statut", labels=["status"])
        for status in TACHE_STATUTS:
            family.add_metric([status], stats.by_status.get(status, 0))
        yield family
        yield GaugeMetricFamily(
            "vorpal_jobs_oldest_pending_seconds",
            "Âge de la plus ancienne tâche échue en attente",
            value=stats.oldest_pending_seconds or 0,
        )

    def _backup(self) -> Iterator[Metric]:  # G3 : aucune étiquette par entreprise
        services = getattr(self._state, "services", None)
        if services is None:
            return
        with Session(services.control_engine) as db:
            late, oldest = stale_companies(db, utc_now())
            failed = failed_verifications(db)  # G4
        yield GaugeMetricFamily("vorpal_backup_failed_verifications", "Entreprises dont la dernière vérification a échoué", value=len(failed))
        yield GaugeMetricFamily("vorpal_backup_late_companies", "Entreprises sans sauvegarde récente", value=len(late))
        yield GaugeMetricFamily("vorpal_backup_oldest_age_seconds", "Âge de la plus ancienne dernière sauvegarde", value=oldest)

    def _projection(self) -> Iterator[Metric]:  # F1 : aucune étiquette par entreprise
        services = getattr(self._state, "services", None)
        if services is None:
            return
        with Session(services.control_engine) as db:
            found = projection_summary(db, utc_now())
        yield GaugeMetricFamily("vorpal_projection_lag_entries", "Changements pas encore projetés", value=found.lag)
        yield GaugeMetricFamily("vorpal_projection_rejected", "Entités mises de côté par la projection", value=found.rejects)
        yield GaugeMetricFamily("vorpal_projection_failing_companies", "Entreprises dont la projection échoue", value=found.failing)
        yield GaugeMetricFamily(
            "vorpal_projection_oldest_measure_age_seconds", "Âge de la plus ancienne mesure de projection",
            value=found.oldest_measure_seconds,
        )

    def _reconcile(self) -> Iterator[Metric]:  # F4 : aucune étiquette par entreprise
        services = getattr(self._state, "services", None)
        if services is None:
            return
        with Session(services.control_engine) as db:
            found = reconcile_summary(db, utc_now())
        for name, help_text, value in (
            ("unresolved", "Entreprises avec un écart d'agrégats non corrigé", found.unresolved),
            ("failing", "Entreprises dont la réconciliation échoue", found.failing),
            ("recent_gap", "Entreprises avec un écart depuis 24 h", found.recent_gaps),
            ("overdue", "Entreprises sans réconciliation aboutie depuis 36 h", found.overdue),
        ):
            yield GaugeMetricFamily(f"vorpal_reconcile_{name}_companies", help_text, value=value)

    def _disk(self) -> Iterator[Metric]:
        usage = shutil.disk_usage(self._disk_path)
        yield GaugeMetricFamily("vorpal_disk_free_bytes", "Espace disque libre", value=usage.free)
        yield GaugeMetricFamily("vorpal_disk_total_bytes", "Taille du disque", value=usage.total)


class Metrics:
    """Un registre par application : aucun état global, les tests restent indépendants."""

    def __init__(self, state: State, disk_path: str) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "vorpal_http_requests_total",
            "Requêtes HTTP",
            ["method", "route", "status_class"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "vorpal_http_request_duration_seconds",
            "Durée des requêtes HTTP",
            ["method", "route"],
            registry=self.registry,
        )
        ProcessCollector(registry=self.registry)
        self.registry.register(_StateCollector(state, disk_path))

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        self.requests.labels(method, route, f"{status // 100}xx").inc()
        self.duration.labels(method, route).observe(seconds)


router = APIRouter()


@router.get("/metrics", include_in_schema=False)
def metrics_endpoint(request: Request) -> Response:
    token: str = request.app.state.settings.metrics_token
    if not token:
        return problem_response(404, "not_found", "Ressource introuvable.")
    scheme, _, given = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), token.encode()):
        return problem_response(
            401, "metrics_token_invalid", "Jeton de métriques absent ou invalide.",
            headers={"WWW-Authenticate": "Bearer"},
        )  # fmt: skip
    metrics: Metrics = request.app.state.metrics
    return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)
