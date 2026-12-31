# ruff: noqa: F811 — la fixture « shop » de F2 est réutilisée
"""F4 : un écart injecté est détecté puis corrigé, sans faux écart ni boucle (SQLite, PostgreSQL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Thread
from typing import Any

import pytest
from sqlalchemy import delete, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.datastructures import State

from tests.plateforme.test_f2_aggregates import TODAY, Shop, cdf, shop, usd  # noqa: F401
from vorpal.modules.ventes.adapters.persistence.models import SalesInvoiceModel
from vorpal.modules.ventes.domain.invoices import InvoiceLine
from vorpal.plateforme.control.models import Entreprise, ReconciliationEtat, Tache
from vorpal.plateforme.dashboard import reconcile
from vorpal.plateforme.dashboard.contract import ProjectorRegistry, default_projectors
from vorpal.plateforme.dashboard.projector import ProjectionRunner
from vorpal.plateforme.dashboard.schema import Aggregate
from vorpal.plateforme.jobs.context import HandlerRegistry
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.observability.metrics import _StateCollector
from vorpal.plateforme.settings import JobsSettings


class Tenants:
    def __init__(self, engines: dict[str, Engine]) -> None:
        self.engines = engines

    @contextmanager
    def open(self, entreprise_id: str) -> Iterator[Engine]:
        yield self.engines[entreprise_id]


def company(control: Engine, slug: str, **extra: Any) -> str:
    values: dict[str, Any] = {"statut": "active", "etat_provisionnement": "termine", **extra}
    with Session(control) as db:
        made = Entreprise(slug=slug, nom=slug, **values)
        db.add(made)
        db.commit()
        return made.id


def run_task(control: Engine, tenants: dict[str, Engine], ident: str) -> None:
    registry = HandlerRegistry()
    reconcile.register_reconcile(registry, default_projectors())
    TaskQueue(control).enqueue(reconcile.DASHBOARD_RECONCILE, entreprise_id=ident)
    Worker(
        control=control, queue=TaskQueue(control), registry=registry, tenants=Tenants(tenants),
        worker_id="f4", settings=JobsSettings(),
    ).run(until_idle=True)


def state(control: Engine, ident: str) -> ReconciliationEtat:
    with Session(control) as db:
        row = db.get(ReconciliationEtat, (ident, "ventes"))
        assert row is not None
        return row


def summary(control: Engine) -> reconcile.ReconcileSummary:
    with Session(control) as db:
        return reconcile.reconcile_summary(db, datetime.now(UTC))


def activity(shop: Shop) -> str:
    first = shop.invoice(usd("100.00"))
    shop.invoice(cdf("250000.00"))
    shop.pay(usd("50.00"), (first, usd("50.00")))
    assert shop.ventes.classic_service
    shop.ventes.classic_service.credit_invoice(
        shop.actor, first, reason="Retour",
        lines=[InvoiceLine(item_code=None, designation="Retour", quantity=Decimal("1"),
                           unit_price_ht=usd("10.00"))],
    )
    return first


@pytest.fixture
def rebuilds(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = ProjectionRunner.rebuild

    def counted(self: ProjectionRunner) -> int:
        calls.append(1)
        return real(self)

    monkeypatch.setattr(ProjectionRunner, "rebuild", counted)
    return calls


def corrupt(engine: Engine, kind: str) -> None:
    a = Aggregate
    target = (a.mesure == "ventes.ca_ttc", a.devise == "USD")
    with engine.begin() as conn:
        if kind == "montant":
            conn.execute(update(a).where(*target).values(montant=Decimal("999.0000")))
        elif kind == "ligne_manquante":
            conn.execute(delete(a).where(*target))
        else:
            conn.execute(insert(a).values(
                projecteur="ventes", mesure="ventes.ca_ttc", jour=TODAY, devise="EUR",
                dimension="", montant=Decimal("1.0000"), nombre=1,
            ))


@pytest.mark.parametrize("kind", ["montant", "ligne_manquante", "ligne_en_trop"])
def test_injected_gap_is_detected_then_fixed(
    shop: Shop, migrated: Engine, rebuilds: list[int], kind: str
) -> None:
    activity(shop)
    shop.runner.run()
    good = shop.stored()
    ident = company(migrated, "a")
    corrupt(shop.engine, kind)
    run_task(migrated, {ident: shop.engine}, ident)
    row = state(migrated, ident)
    assert (row.statut, row.ecarts, len(rebuilds)) == ("corrige", 0, 1)
    assert row.dernier_ecart_le is not None and row.verifie_le is not None
    assert shop.stored() == good
    found = summary(migrated)
    assert (found.recent_gaps, found.unresolved, found.failing, found.overdue) == (1, 0, 0, 0)


def test_lagging_projection_is_not_a_gap(shop: Shop, migrated: Engine, rebuilds: list[int]) -> None:
    activity(shop)  # jamais projeté
    shop.runner.run()
    shop.invoice(usd("7.00"))  # en retard sur les sources
    reader = reconcile.load_control_reader("ventes")
    assert reader is not None
    before, lag = shop.stored(), shop.runner.status().lag
    found = reconcile.compare(shop.runner, "ventes", reader)
    assert found.anomalies == 0 and lag > 0
    assert (shop.stored(), shop.runner.status().lag) == (before, lag)  # rien n'a été écrit
    assert rebuilds == []


def test_change_during_comparison_is_not_a_gap(shop: Shop) -> None:
    """Une vente validée entre la lecture des agrégats et celle des sources ne doit rien fausser."""
    if shop.engine.dialect.name != "postgresql":
        pytest.skip("écriture concurrente : PostgreSQL seulement")
    activity(shop)
    shop.runner.run()
    real = reconcile.load_control_reader("ventes")
    assert real is not None

    projector = default_projectors().get("ventes")
    assert projector is not None
    other = Thread(target=ProjectionRunner(shop.engine, projector).run, daemon=True)

    def reader(conn: Any) -> Any:
        shop.invoice(usd("33.00"))  # autre connexion, pendant la comparaison
        other.start()  # second worker : il attend le verrou
        other.join(1)
        assert other.is_alive()
        return real(conn)

    assert reconcile.compare(shop.runner, "ventes", reader).anomalies == 0
    other.join(20)
    assert not other.is_alive() and shop.runner.status().lag == 0
    shop.assert_matches_sources()


def test_crash_during_rebuild_stays_visible_then_recovers(
    shop: Shop, migrated: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    activity(shop)
    shop.runner.run()
    good = shop.stored()
    ident = company(migrated, "a")
    corrupt(shop.engine, "montant")

    def dies(self: ProjectionRunner) -> int:
        raise RuntimeError("panne")

    with monkeypatch.context() as patch:
        patch.setattr(ProjectionRunner, "rebuild", dies)
        run_task(migrated, {ident: shop.engine}, ident)
    row = state(migrated, ident)
    assert row.statut == "erreur" and row.verifie_le is None
    assert summary(migrated).recent_gaps == 1
    with Session(migrated) as db:  # la relance différée de la file est menée tout de suite
        db.execute(update(Tache).values(planifiee_le=datetime.now(UTC) - timedelta(minutes=1)))
        db.commit()
    run_task(migrated, {ident: shop.engine}, ident)  # la relance corrige, le contrôle suivant confirme
    row = state(migrated, ident)
    assert row.statut == "ok" and row.verifie_le is not None and row.dernier_ecart_le is not None
    assert shop.stored() == good


def test_persisting_gap_does_not_rebuild_in_a_loop(
    shop: Shop, migrated: Engine, rebuilds: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    activity(shop)
    real = reconcile.load_control_reader("ventes")
    assert real is not None

    def wrong(conn: Any) -> Any:  # simule une erreur de calcul : aucune reconstruction n'y change rien
        rows, unreadable = real(conn)
        return [(m, d, c, a + 1, n) for m, d, c, a, n in rows], unreadable

    load = reconcile.load_control_reader
    monkeypatch.setattr(reconcile, "load_control_reader", lambda name: wrong if name == "ventes" else load(name))
    ident = company(migrated, "a")
    for _ in range(3):
        run_task(migrated, {ident: shop.engine}, ident)
    assert (state(migrated, ident).statut, len(rebuilds)) == ("persistant", 1)
    assert summary(migrated).unresolved == 1


def test_calculation_error_in_the_projector_is_seen(
    shop: Shop, migrated: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le contrôle est indépendant : un lecteur F2 faux ne peut pas se valider lui-même."""
    from vorpal.modules.ventes.adapters.persistence import aggregates as f2

    activity(shop)
    original = f2._SqlSalesAggregateReader._payment

    def doubled(self: Any, payment_id: str) -> Any:
        effect = original(self, payment_id)
        return type(effect)(effect.facts * 2, effect.related)

    monkeypatch.setattr(f2._SqlSalesAggregateReader, "_payment", doubled)
    ident = company(migrated, "a")
    run_task(migrated, {ident: shop.engine}, ident)
    assert state(migrated, ident).statut == "persistant"


def test_unreadable_invoice_is_reported(shop: Shop, migrated: Engine) -> None:
    invoice = activity(shop)
    with shop.engine.begin() as conn:
        conn.execute(update(SalesInvoiceModel).where(SalesInvoiceModel.id == invoice).values(total_ttc=None))
    ident = company(migrated, "a")
    run_task(migrated, {ident: shop.engine}, ident)
    row = state(migrated, ident)
    assert row.statut == "persistant" and row.ecarts >= 1


def test_suspended_and_maintenance_companies(shop: Shop, migrated: Engine) -> None:
    activity(shop)
    old = datetime.now(UTC) - timedelta(days=3)
    company(migrated, "s", statut="suspendue", cree_le=old)
    busy = company(migrated, "m", maintenance=True, cree_le=old)
    run_task(migrated, {busy: shop.engine}, busy)
    with Session(migrated) as db:
        assert db.scalars(select(ReconciliationEtat)).all() == []
    assert summary(migrated).overdue == 1  # la suspendue ne compte pas


def test_failure_and_absence_are_visible_without_company_data(
    shop: Shop, migrated: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    activity(shop)

    def broken(conn: Any) -> Any:
        raise RuntimeError("SENTINELLE-CLIENT 250000")

    monkeypatch.setattr(reconcile, "load_control_reader", lambda name: broken)
    ident = company(migrated, "secretco", cree_le=datetime.now(UTC) - timedelta(days=3))
    run_task(migrated, {ident: shop.engine}, ident)
    row = state(migrated, ident)
    assert (row.statut, row.verifie_le) == ("erreur", None)
    services = State()
    services.services = type("S", (), {"control_engine": migrated})()
    metrics = {m.name: m.samples[0] for m in _StateCollector(services, ".")._reconcile()}
    assert metrics["vorpal_reconcile_failing_companies"].value == 1
    assert metrics["vorpal_reconcile_overdue_companies"].value == 1
    assert all(s.labels == {} for s in metrics.values())
    assert "SENTINELLE" not in caplog.text and "secretco" not in caplog.text


def test_two_companies_are_isolated(shop: Shop, migrated: Engine, tmp_path: Path) -> None:
    activity(shop)
    shop.runner.run()
    ident, other = company(migrated, "a"), company(migrated, "b")
    corrupt(shop.engine, "montant")
    run_task(migrated, {ident: shop.engine, other: shop.engine}, ident)
    with Session(migrated) as db:
        assert {r.entreprise_id for r in db.scalars(select(ReconciliationEtat))} == {ident}


def test_schedule_and_architecture() -> None:
    assert reconcile.reconcile_schedules(ProjectorRegistry()) == []
    assert reconcile.reconcile_schedules(default_projectors())[0].portee == "par_entreprise"
    source = Path(reconcile.__file__).read_text(encoding="utf-8")
    assert "vorpal.modules" not in source
    control = (Path(__file__).resolve().parents[2]
               / "vorpal/modules/ventes/adapters/persistence/control_totals.py").read_text(encoding="utf-8")
    assert "persistence.aggregates" not in control and "dashboard" not in control
