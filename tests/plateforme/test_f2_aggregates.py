"""F2 : agrégats Ventes sur de vraies écritures du module, comparés aux sources (SQLite, PostgreSQL)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine

from vorpal.core import (
    AppConfig,
    AppContext,
    AuditLog,
    AuthorizationService,
    Currency,
    EventBus,
    InMemoryEventStore,
    ModuleRegistry,
    Money,
    ServiceRegistry,
    User,
)
from vorpal.modules.ventes.domain.invoices import InvoiceLine, InvoiceStatus
from vorpal.modules.ventes.domain.payments import PaymentMethod, PaymentStatus
from vorpal.modules.ventes.module import VentesModule
from vorpal.modules.ventes.ports import aggregates as port
from vorpal.plateforme.audit.changes import install_change_tracking, load_entities
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.dashboard import aggregates
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.jobs import dashboard_schedules
from vorpal.plateforme.dashboard.projector import ProjectionRunner
from vorpal.plateforme.dashboard.schema import Aggregate, Reject

NOW = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)
TODAY = NOW.date()
DUE = date(2026, 12, 23)
FIRST, LAST = date(2000, 1, 1), date(2100, 1, 1)
ALL = frozenset({"ventes.view", "ventes.create", "ventes.confirm", "ventes.admin"})


def usd(value: str) -> Money:
    return Money(Decimal(value), Currency.USD)


def cdf(value: str) -> Money:
    return Money(Decimal(value), Currency.CDF)


@dataclass
class Shop:
    engine: Engine
    ventes: VentesModule
    actor: User
    customer: str
    runner: ProjectionRunner

    def invoice(self, price: Money, due: date = DUE, day: date = TODAY) -> str:
        assert self.ventes.invoice_service and self.ventes.classic_service
        draft = self.ventes.invoice_service.create_draft(
            self.actor, customer_id=self.customer, currency=price.currency, invoice_date=day,
            due_date=due, lines=(InvoiceLine(item_code=None, designation="Article",
                                             quantity=Decimal("1"), unit_price_ht=price),),
        )
        return self.ventes.classic_service.issue_invoice(self.actor, draft.id).id

    def pay(self, amount: Money, *invoices: tuple[str, Money]) -> str:
        assert self.ventes.classic_service
        return self.ventes.classic_service.record_payment(
            self.actor, customer_id=self.customer, amount=amount, method=PaymentMethod.CASH,
            allocations=invoices,
        ).id

    def totals(self, measure: str) -> dict[tuple[str, date], tuple[Decimal, int]]:
        with self.engine.connect() as conn:
            found = aggregates.daily_totals(conn, measure, FIRST, LAST)
        return {(t.currency, t.day): (t.amount, t.count) for t in found}

    def stored(self) -> list[tuple[object, ...]]:
        a = Aggregate
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(a.mesure, a.jour, a.devise, a.montant, a.nombre)
                .order_by(a.mesure, a.jour, a.devise)
            ).all()
            assert conn.execute(select(Reject.erreur)).all() == []
        return [tuple(r) for r in rows]

    def assert_matches_sources(self) -> None:
        """Les agrégats égalent un recalcul indépendant depuis les services Ventes."""
        assert self.ventes.query_service and self.ventes.uow_factory
        expected: dict[tuple[str, date, str], list[Decimal]] = defaultdict(list)
        for v in self.ventes.query_service.list_invoices(self.actor):
            inv = v.invoice
            if inv.status not in (InvoiceStatus.VALIDATED, InvoiceStatus.CERTIFIED):
                continue
            assert inv.total_ht and inv.total_ttc
            note = inv.invoice_type == "avoir"
            ht, ttc = ("ventes.avoirs_ht", "ventes.avoirs_ttc") if note else (
                "ventes.ca_ht", "ventes.ca_ttc")
            expected[ht, inv.invoice_date, inv.currency.value].append(inv.total_ht.amount)
            expected[ttc, inv.invoice_date, inv.currency.value].append(inv.total_ttc.amount)
            if v.is_unpaid:
                expected["ventes.creances", inv.due_date, inv.currency.value].append(
                    v.net_due.amount)
        with self.ventes.uow_factory() as uow:
            for p in uow.payments.list_by_customer(self.customer):
                if p.status == PaymentStatus.RECORDED:
                    expected["ventes.encaissements", p.payment_date, p.currency.value].append(
                        p.amount.amount)
        found = {(m, d, c): (a, n) for m, d, c, a, n in self.stored()}
        assert found == {k: (sum(v, Decimal(0)), len(v)) for k, v in expected.items()}


@pytest.fixture
def shop(engine: Engine) -> Shop:
    ctx = AppContext(
        event_bus=EventBus(store=InMemoryEventStore()), services=ServiceRegistry(),
        config=AppConfig(env="test", db_url=str(engine.url)), db=engine, audit=AuditLog(),
        authz=AuthorizationService(), clock=lambda: NOW,
    )
    ventes = VentesModule()
    registry = ModuleRegistry()
    registry.register(ventes)
    registry.start_all(ctx)
    apply_schema(engine)
    install_change_tracking(engine, [e for e in load_entities() if e.module == "ventes"])
    actor = User(id="U1", username="josh", direct_permissions=ALL)
    assert ventes.customer_service
    customer = ventes.customer_service.create_customer(actor, name="Client F2").id
    projector = default_projectors().get("ventes")
    assert projector is not None
    return Shop(engine, ventes, actor, customer, ProjectionRunner(engine, projector))


def test_usd_and_cdf_are_never_added_together(shop: Shop) -> None:
    first = shop.invoice(usd("100.00"))
    shop.invoice(cdf("250000.00"))
    shop.pay(usd("50.00"), (first, usd("50.00")))
    shop.runner.run()
    assert shop.totals(aggregates.SALES_HT) == {
        ("CDF", TODAY): (Decimal("250000"), 1), ("USD", TODAY): (Decimal("100"), 1)}
    assert shop.totals(aggregates.SALES_TTC) == {
        ("CDF", TODAY): (Decimal("290000"), 1), ("USD", TODAY): (Decimal("116"), 1)}
    assert shop.totals(aggregates.COLLECTED) == {("USD", TODAY): (Decimal("50"), 1)}
    assert shop.totals(aggregates.RECEIVABLE) == {
        ("CDF", DUE): (Decimal("290000"), 1), ("USD", DUE): (Decimal("66"), 1)}
    shop.assert_matches_sources()


def test_payment_cancellation_restores_the_receivable(shop: Shop) -> None:
    invoice = shop.invoice(usd("100.00"))
    payment = shop.pay(usd("116.00"), (invoice, usd("116.00")))
    shop.runner.run()
    assert shop.totals(aggregates.RECEIVABLE) == {}
    assert shop.ventes.classic_service
    shop.ventes.classic_service.cancel_payment(shop.actor, payment)
    shop.runner.run()
    assert shop.totals(aggregates.COLLECTED) == {}
    assert shop.totals(aggregates.RECEIVABLE) == {("USD", DUE): (Decimal("116"), 1)}
    shop.assert_matches_sources()


def test_partial_then_total_credit_note(shop: Shop) -> None:
    invoice = shop.invoice(usd("100.00"))
    other = shop.invoice(cdf("1000.00"))
    shop.runner.run()
    assert shop.ventes.classic_service
    shop.ventes.classic_service.credit_invoice(
        shop.actor, invoice, reason="Retour partiel",
        lines=[InvoiceLine(item_code=None, designation="Retour", quantity=Decimal("1"),
                           unit_price_ht=usd("40.00"))],
    )
    shop.runner.run()
    assert shop.totals(aggregates.CREDIT_TTC) == {("USD", TODAY): (Decimal("46.40"), 1)}
    assert shop.totals(aggregates.RECEIVABLE)["USD", DUE] == (Decimal("69.60"), 1)
    shop.assert_matches_sources()
    shop.ventes.classic_service.cancel_invoice(shop.actor, other, reason="Erreur")
    shop.runner.run()
    # Le facturé brut reste ; l'avoir le compense ; plus de créance en CDF.
    assert shop.totals(aggregates.SALES_TTC)["CDF", TODAY] == (Decimal("1160"), 1)
    assert shop.totals(aggregates.CREDIT_TTC)["CDF", TODAY] == (Decimal("1160"), 1)
    assert ("CDF", DUE) not in shop.totals(aggregates.RECEIVABLE)
    shop.assert_matches_sources()


def test_advance_allocated_later_and_drafts_ignored(shop: Shop) -> None:
    assert shop.ventes.classic_service and shop.ventes.invoice_service
    advance = shop.pay(usd("200.00"))
    shop.ventes.invoice_service.create_draft(
        shop.actor, customer_id=shop.customer, currency=Currency.USD, due_date=DUE,
        lines=(InvoiceLine(item_code=None, designation="Brouillon", quantity=Decimal("1"),
                           unit_price_ht=usd("999.00")),),
    )
    shop.runner.run()
    assert shop.totals(aggregates.SALES_TTC) == {}
    assert shop.totals(aggregates.COLLECTED) == {("USD", TODAY): (Decimal("200"), 1)}
    invoice = shop.invoice(usd("100.00"))
    shop.runner.run()
    shop.ventes.classic_service.allocate_payment(shop.actor, advance, invoice, usd("116.00"))
    shop.runner.run()
    assert shop.totals(aggregates.RECEIVABLE) == {}
    assert shop.totals(aggregates.COLLECTED) == {("USD", TODAY): (Decimal("200"), 1)}
    shop.assert_matches_sources()


def test_rebuild_equals_incremental(shop: Shop) -> None:
    assert shop.ventes.classic_service
    paid = shop.invoice(usd("80.00"))
    payment = shop.pay(usd("30.00"), (paid, usd("30.00")))
    shop.runner.run()
    shop.ventes.classic_service.cancel_payment(shop.actor, payment)
    credited = shop.invoice(cdf("5000.00"), due=date(2027, 1, 15))
    shop.ventes.classic_service.credit_invoice(shop.actor, credited, reason="Geste")
    shop.pay(usd("10.00"), (paid, usd("10.00")))
    shop.runner.run()
    incremental = shop.stored()
    shop.runner.rebuild()
    assert shop.stored() == incremental
    shop.assert_matches_sources()


def test_aging_buckets_per_currency(shop: Shop) -> None:
    as_of = date(2026, 11, 23)
    old = date(2026, 1, 1)
    for due, price in (
        (date(2026, 11, 23), "1.00"),  # échéance du jour : non échu
        (date(2026, 11, 22), "2.00"),  # 1 jour
        (date(2026, 10, 24), "3.00"),  # 30 jours
        (date(2026, 10, 23), "4.00"),  # 31 jours
        (date(2026, 8, 25), "5.00"),   # 90 jours
        (date(2026, 8, 24), "6.00"),   # 91 jours
    ):
        shop.invoice(usd(price), due=due, day=old)
    shop.invoice(cdf("100.00"), due=date(2026, 11, 1), day=old)
    shop.runner.run()
    with shop.engine.connect() as conn:
        found = aggregates.receivables_aging(conn, as_of)
    assert [(b.currency, b.bucket, b.amount, b.count) for b in found] == [
        ("CDF", "1_30", Decimal("116"), 1),
        ("USD", "non_echu", Decimal("1.16"), 1),
        ("USD", "1_30", Decimal("5.80"), 2),
        ("USD", "31_60", Decimal("4.64"), 1),
        ("USD", "61_90", Decimal("5.80"), 1),
        ("USD", "plus_90", Decimal("6.96"), 1),
    ]


def test_platform_and_module_agree_on_measure_names() -> None:
    assert set(aggregates.MEASURES) == {
        port.SALES_HT, port.SALES_TTC, port.CREDIT_HT, port.CREDIT_TTC,
        port.COLLECTED, port.RECEIVABLE,
    }


def test_production_registry_schedules_the_ventes_projector() -> None:
    assert [p.name for p in default_projectors()] == ["achats", "ventes"]  # triés par nom
    assert dashboard_schedules(default_projectors())[0].portee == "par_entreprise"


def test_unknown_measure_is_refused(shop: Shop) -> None:
    with shop.engine.connect() as conn, pytest.raises(ValueError):
        aggregates.daily_totals(conn, "ventes.inconnue", FIRST, LAST)


@pytest.mark.parametrize("missing", ["vorpal.modules.ventes", "une_dependance"])
def test_only_an_absent_module_is_tolerated(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    real = aggregates.importlib.import_module

    def fail(name: str) -> object:
        if missing != "une_dependance" and not name.startswith(missing):
            return real(name)  # les autres modules restent présents
        raise ModuleNotFoundError(name=missing)

    monkeypatch.setattr(aggregates.importlib, "import_module", fail)
    if missing == "une_dependance":
        with pytest.raises(ModuleNotFoundError):
            aggregates.load_ventes_projector()
    else:
        assert [p.name for p in default_projectors()] == ["achats"]
