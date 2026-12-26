"""F1 : tâches G2, rapport de retard, métriques, déclencheur et écouteurs du runtime."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.datastructures import State

from tests.plateforme.conftest import FakeClock
from tests.plateforme.f1_helpers import FakeProjector, make_tenant, save_doc
from tests.plateforme.test_runtime import RecordingStrategy, add_light_company, make_runtime
from vorpal.core.events import Event, EventBus
from vorpal.plateforme.control.models import Entreprise, ProjectionEtat
from vorpal.plateforme.dashboard.contract import ProjectorRegistry, default_projectors
from vorpal.plateforme.dashboard.jobs import (
    DASHBOARD_PROJECT,
    DASHBOARD_REBUILD,
    dashboard_schedules,
    projection_summary,
    projection_trigger,
    register_dashboard,
)
from vorpal.plateforme.jobs.context import HandlerRegistry
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.observability.metrics import _StateCollector
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.settings import JobsSettings


class Tenants:
    def __init__(self, path: Path) -> None:
        self.url = f"sqlite:///{path}"

    @contextmanager
    def open(self, entreprise_id: str) -> Iterator[Engine]:
        engine = create_engine(self.url)
        try:
            yield engine
        finally:
            engine.dispose()


def company(control: Engine, **extra: object) -> str:
    with Session(control) as db:
        made = Entreprise(slug="f1co", nom="F1", statut="active", **extra)
        db.add(made)
        db.commit()
        return made.id


def work(control: Engine, tenants: Tenants) -> None:
    registry = HandlerRegistry()
    register_dashboard(registry, ProjectorRegistry([FakeProjector()]))
    Worker(control=control, queue=TaskQueue(control), registry=registry, tenants=tenants, worker_id="f1", settings=JobsSettings()).run(until_idle=True)


@pytest.fixture
def tenants(tmp_path: Path) -> Tenants:
    made = Tenants(tmp_path / "tenant.db")
    engine = create_engine(made.url)
    make_tenant(engine)
    save_doc(engine, "a", "10")
    engine.dispose()
    return made


@pytest.mark.parametrize("task", [DASHBOARD_PROJECT, DASHBOARD_REBUILD])
def test_job_projects_and_reports(migrated: Engine, tenants: Tenants, task: str) -> None:
    ident = company(migrated)
    TaskQueue(migrated).enqueue(task, entreprise_id=ident)
    work(migrated, tenants)
    with Session(migrated) as db:
        row = db.get(ProjectionEtat, (ident, "factice"))
        assert row is not None and (row.retard, row.rejets, row.en_erreur) == (0, 0, False)
        summary = projection_summary(db, datetime.now(UTC))
    assert (summary.lag, summary.failing) == (0, 0)
    assert TaskQueue(migrated).stats().by_status.get("terminee") == 1


def test_company_in_maintenance_is_left_alone(migrated: Engine, tenants: Tenants) -> None:
    ident = company(migrated, maintenance=True)
    TaskQueue(migrated).enqueue(DASHBOARD_PROJECT, entreprise_id=ident)
    work(migrated, tenants)
    with Session(migrated) as db:
        assert db.get(ProjectionEtat, (ident, "factice")) is None


def test_bus_trigger_is_deduplicated(migrated: Engine) -> None:
    ident, queue, bus = company(migrated), TaskQueue(migrated), EventBus()
    projection_trigger(queue)(ident, bus)
    bus.publish(Event(type="ventes.invoice.issued"))
    bus.publish(Event(type="payment.received"))
    assert queue.stats().by_status == {"en_attente": 1}


def test_no_projector_means_no_schedule() -> None:
    assert dashboard_schedules(default_projectors()) == []
    assert dashboard_schedules(ProjectorRegistry([FakeProjector()]))[0].portee == "par_entreprise"


def test_runtime_attaches_listeners_to_the_company_bus(migrated: Engine, tmp_path: Path, clock: FakeClock) -> None:
    strategy, box = RecordingStrategy(tmp_path), SecretBox(KeyRing.from_entries([generate_master_key("k1")]))
    ident = add_light_company(migrated, strategy, box, "ecoute")
    queue = TaskQueue(migrated)
    runtime = make_runtime(migrated, strategy, box, clock, bus_listeners=(projection_trigger(queue),))
    try:
        with runtime.acquire(ident) as tenant:
            tenant.app.event_bus.publish(Event(type="ventes.invoice.issued"))
    finally:
        runtime.close()
    assert queue.stats().by_status == {"en_attente": 1}


def test_dashboard_imports_no_business_module() -> None:
    folder = Path(__file__).resolve().parents[2] / "vorpal/plateforme/dashboard"
    assert [p.name for p in folder.glob("*.py") if "vorpal.modules" in p.read_text(encoding="utf-8")] == []


def test_metrics_expose_the_projection_lag(migrated: Engine) -> None:
    ident = company(migrated)
    with Session(migrated) as db:
        db.add(ProjectionEtat(entreprise_id=ident, projecteur="factice", retard=4, rejets=1, en_erreur=True, mesure_le=datetime.now(UTC)))
        db.commit()
    state = State()
    state.services = SimpleNamespace(control_engine=migrated)
    found = {m.name: m.samples[0].value for m in _StateCollector(state, ".")._projection()}
    assert found["vorpal_projection_lag_entries"] == 4
    assert (found["vorpal_projection_rejected"], found["vorpal_projection_failing_companies"]) == (1, 1)
