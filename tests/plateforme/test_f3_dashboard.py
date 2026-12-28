"""F3 : route du tableau de bord (droits, devises, états, isolation, cache, lecture seule des agrégats)."""

from __future__ import annotations

import time
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event, insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    READER_A,
    World,
    login_ok,
    new_client,
)
from tests.plateforme.d3_world import activate_sales
from vorpal.core import Currency, Money, User
from vorpal.modules.ventes.domain.invoices import InvoiceLine
from vorpal.modules.ventes.domain.payments import PaymentMethod
from vorpal.plateforme.api.routes import dashboard
from vorpal.plateforme.audit.changes import install_change_tracking
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.control.models import Abonnement, Entreprise
from vorpal.plateforme.dashboard import aggregates as agg
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.projector import ProjectionRunner
from vorpal.plateforme.dashboard.schema import Aggregate
from vorpal.plateforme.dashboard.summary import last_months, period_start, read_sales

box = aw.box
strategy = aw.strategy
world = aw.world

URL = "/api/v1/dashboard"
TODAY = date(2026, 11, 29)  # le jour de FakeClock (un dimanche)
ACTOR = User(
    id="U1", username="josh",
    direct_permissions=frozenset({"ventes.view", "ventes.create", "ventes.confirm", "ventes.admin"}),
)


def prepare(world: World, *, build: bool = True) -> None:
    activate_sales(world)
    for company in (world.company_a, world.company_b):
        with world.runtime.acquire(company) as tenant:
            apply_schema(tenant.engine)
            install_change_tracking(tenant.engine)
    if build:
        project(world)


def project(world: World) -> None:
    projector = default_projectors().get("ventes")
    assert projector is not None
    for company in (world.company_a, world.company_b):
        with world.runtime.acquire(company) as tenant:
            ProjectionRunner(tenant.engine, projector).run()


def sell(world: World, price: str, currency: Currency, day: date = TODAY, paid: str | None = None) -> None:
    with world.runtime.acquire(world.company_a) as tenant:
        ventes: Any = tenant.module("ventes")
        customer = ventes.customer_service.create_customer(ACTOR, name=f"C {time.monotonic_ns()}").id
        draft = ventes.invoice_service.create_draft(
            ACTOR, customer_id=customer, currency=currency, invoice_date=day,
            due_date=day + timedelta(days=10),
            lines=(InvoiceLine(item_code=None, designation="Article", quantity=Decimal("1"),
                               unit_price_ht=Money(Decimal(price), currency)),),
        )
        invoice = ventes.classic_service.issue_invoice(ACTOR, draft.id)
        if paid is not None:
            amount = Money(Decimal(paid), currency)
            ventes.classic_service.record_payment(
                ACTOR, customer_id=customer, amount=amount, method=PaymentMethod.CASH,
                allocations=((invoice.id, amount),),
            )


def client(world: World, email: str) -> TestClient:
    found = new_client(aw.build_app(world, dashboard.router))
    login_ok(found, email)
    return found


def get(found: TestClient, period: str = "mois") -> dict[str, Any]:
    response = found.get(URL, params={"period": period})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def by_currency(body: dict[str, Any]) -> dict[str, Any]:
    return {c["devise"]: c for c in body["ventes"]["devises"]}


def test_periods_and_months() -> None:
    assert period_start("jour", TODAY) == TODAY
    assert period_start("semaine", TODAY) == date(2026, 11, 23)
    assert period_start("mois", TODAY) == date(2026, 11, 1)
    assert period_start("annee", TODAY) == date(2026, 1, 1)
    assert last_months(date(2027, 2, 3))[0] == date(2026, 9, 1)


def test_without_module_the_source_is_unavailable(world: World) -> None:
    body = get(client(world, ADMIN_A))
    assert body["ventes"]["etat"] == "non_disponible"
    assert body["ventes"]["devises"] == []


def test_never_projected_is_computing_then_a_real_zero(world: World) -> None:
    prepare(world, build=False)
    found = client(world, ADMIN_A)
    assert get(found)["ventes"]["etat"] == "en_calcul"
    project(world)
    sales = get(client(world, ADMIN_A))["ventes"]
    assert (sales["etat"], sales["devises"], sales["a_jour"]) == ("disponible", [], True)
    assert sales["mis_a_jour_le"] is not None


def test_currencies_periods_and_receivables(world: World) -> None:
    prepare(world, build=False)
    sell(world, "100", Currency.USD, paid="40")
    sell(world, "50", Currency.USD, day=date(2026, 9, 1))  # échue le 11/09 : 79 jours de retard
    sell(world, "200000", Currency.CDF, day=date(2026, 11, 2))
    project(world)
    found = client(world, ADMIN_A)
    month, today, year = (by_currency(get(found, p)) for p in ("mois", "jour", "annee"))

    assert set(month) == {"CDF", "USD"}  # jamais une somme entre devises
    assert Decimal(month["USD"]["ca_net_ht"]) == 100
    assert Decimal(year["USD"]["ca_net_ht"]) == 150
    assert month["USD"]["nombre_factures"] == 1
    assert Decimal(month["USD"]["encaissements"]) == 40
    assert Decimal(today["CDF"]["ca_net_ht"]) == 0  # zéro réel, pas une absence
    assert Decimal(month["CDF"]["ca_net_ht"]) == 200000
    buckets = {b["code"]: b["nombre"] for b in month["USD"]["creances"]["tranches"]}
    assert buckets == {"non_echu": 1, "1_30": 0, "31_60": 0, "61_90": 1, "plus_90": 0}
    owed = month["USD"]["creances"]
    assert Decimal(owed["total"]) > Decimal(owed["echu"]) > 0
    months = {m["mois"]: Decimal(m["ca_net_ht"]) for m in month["USD"]["mensuel"]}
    assert (len(months), months["2026-09"], months["2026-10"], months["2026-11"]) == (6, 50, 0, 100)
    assert all(isinstance(v, str) for k, v in month["USD"].items() if k.startswith("ca_"))


def test_rights_and_session(world: World) -> None:
    prepare(world, build=False)
    sell(world, "100", Currency.USD)
    project(world)
    assert get(client(world, READER_A))["ventes"]["etat"] == "disponible"
    get(client(world, ADMIN_A))  # remplit le cache...
    assert get(client(world, NOBODY_A))["ventes"] is None  # ...qui ne contourne pas les droits
    anonymous = new_client(aw.build_app(world, dashboard.router))
    assert anonymous.get(URL).status_code == 401
    assert client(world, ADMIN_A).get(URL, params={"period": "siecle"}).status_code == 422


def test_companies_are_isolated(world: World) -> None:
    prepare(world, build=False)
    sell(world, "100", Currency.USD)
    project(world)
    app = aw.build_app(world, dashboard.router)
    seen = {}
    for email in (ADMIN_A, ADMIN_B):
        found = new_client(app)
        login_ok(found, email)
        seen[email] = get(found)  # même application, donc même cache
    assert seen[ADMIN_A]["ventes"]["devises"]
    assert seen[ADMIN_B]["ventes"]["devises"] == []


def test_suspended_or_in_maintenance(world: World) -> None:
    prepare(world)
    found, other = client(world, ADMIN_A), client(world, ADMIN_B)
    with Session(world.control) as db:
        db.get(Entreprise, world.company_a).maintenance = True  # type: ignore[union-attr]
        db.add(Abonnement(entreprise_id=world.company_b, statut="suspendu", delai_grace_jours=0))
        db.commit()
    assert found.get(URL).status_code == 503
    assert other.get(URL).status_code in (401, 403)


def test_pending_changes_rejects_and_cache(world: World) -> None:
    prepare(world)
    found = client(world, ADMIN_A)
    assert get(found)["ventes"]["a_jour"] is True
    sell(world, "100", Currency.USD)
    assert get(found)["ventes"]["a_jour"] is True  # cache court
    assert get(client(world, ADMIN_A))["ventes"]["a_jour"] is False  # application neuve : relecture


def test_only_aggregate_tables_are_read(world: World) -> None:
    prepare(world, build=False)
    sell(world, "100", Currency.USD)
    project(world)
    statements: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement.lower())

    with world.runtime.acquire(world.company_a) as tenant:
        projector = default_projectors().get("ventes")
        assert projector is not None
        event.listen(tenant.engine, "before_cursor_execute", spy)
        try:
            read_sales(tenant.engine, projector, "annee", TODAY)
        finally:
            event.remove(tenant.engine, "before_cursor_execute", spy)
    sql = "\n".join(statements)
    assert "plateforme_agregats" in sql
    assert "ventes_" not in sql


def test_three_years_answer_under_500_ms(engine: Engine) -> None:
    """3 ans, 2 devises, toutes les mesures, chaque jour ; PostgreSQL si la variable est posée."""
    apply_schema(engine)
    install_change_tracking(engine, [])
    projector = default_projectors().get("ventes")
    assert projector is not None
    ProjectionRunner(engine, projector).run()
    days = [TODAY - timedelta(days=n) for n in range(3 * 365)]
    with engine.begin() as conn:
        conn.execute(insert(Aggregate), [
            {"projecteur": "ventes", "mesure": m, "jour": d, "devise": c, "dimension": "",
             "montant": Decimal("1234.5000"), "nombre": 3}
            for m in agg.MEASURES for d in days for c in ("USD", "CDF")
        ])
    timings = []
    for _ in range(5):
        start = time.perf_counter()
        status, currencies = read_sales(engine, projector, "annee", TODAY)
        timings.append(time.perf_counter() - start)
    assert status.state == "disponible" and len(currencies) == 2
    print(f"\nF3 lecture 3 ans ({engine.dialect.name}) : max {max(timings) * 1000:.0f} ms")
    assert max(timings) < 0.5
