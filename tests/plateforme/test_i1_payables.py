"""I1 : agrégat des dettes (F1) et réconciliation (F4), SQLite et PostgreSQL."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.engine import Engine

from vorpal.core import (
    AppConfig,
    AppContext,
    AuditLog,
    AuthorizationService,
    EventBus,
    InMemoryEventStore,
    ModuleRegistry,
    ServiceRegistry,
    User,
)
from vorpal.modules.achats.adapters.persistence.control_totals import control_totals
from vorpal.modules.achats.manifest import ACHATS_PERMISSIONS
from vorpal.modules.achats.module import AchatsModule
from vorpal.plateforme.audit.changes import install_change_tracking, load_entities
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.projector import ProjectionRunner
from vorpal.plateforme.dashboard.reconcile import compare
from vorpal.plateforme.dashboard.schema import Aggregate

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def test_payables_are_projected_and_reconciled(engine: Engine) -> None:
    ctx = AppContext(
        event_bus=EventBus(store=InMemoryEventStore()), services=ServiceRegistry(),
        config=AppConfig(env="test", db_url=str(engine.url)), db=engine, audit=AuditLog(),
        authz=AuthorizationService(), clock=lambda: NOW,
    )
    module = AchatsModule()
    registry = ModuleRegistry()
    registry.register(module)
    registry.start_all(ctx)
    apply_schema(engine)
    install_change_tracking(engine, [e for e in load_entities() if e.module == "achats"])
    actor = User(id="U1", username="josh", direct_permissions=set(ACHATS_PERMISSIONS))
    api = module.api
    assert api is not None
    api.create_supplier(actor, supplier_id="s1", name="S", nif="A1", payment_terms_days=10, currency="USD")
    api.create_order(actor, order_id="o1", supplier_id="s1", order_date=date(2026, 11, 1), currency="USD",
                     lines=[{"item_code": "A", "designation": "A", "quantity": "3", "unit_price_ht": "10", "vat_rate": "0.16"}])
    api.order_action(actor, "o1", "confirm")
    api.receive(actor, "o1", receipt_id="r1", receipt_date=date(2026, 11, 2), lines=[{"order_line_id": "o1-1", "quantity": "3"}])
    api.record_invoice(actor, invoice_id="i1", purchase_order_id="o1", reference="F1", invoice_date=date(2026, 11, 3),
                       due_date=None, lines=[{"order_line_id": "o1-1", "quantity": "3", "unit_price_ht": None}])
    projector = default_projectors().get("achats")
    assert projector is not None
    runner = ProjectionRunner(engine, projector)

    def stored() -> list[tuple[str, date, str, Decimal, int]]:
        with engine.connect() as conn:
            rows = conn.execute(select(Aggregate.mesure, Aggregate.jour, Aggregate.devise, Aggregate.montant, Aggregate.nombre))
            return [(m, d, c, Decimal(a), n) for m, d, c, a, n in rows if n]

    runner.run()
    assert stored() == [("achats.dettes", date(2026, 11, 13), "USD", Decimal("34.80"), 1)]
    assert compare(runner, "achats", control_totals).anomalies == 0
    with engine.begin() as conn:
        conn.execute(update(Aggregate).values(montant="1"))
    assert compare(runner, "achats", control_totals).anomalies > 0
    runner.rebuild()
    assert compare(runner, "achats", control_totals).anomalies == 0
    api.cancel_invoice(actor, "i1")
    runner.run()
    assert stored() == []
