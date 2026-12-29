"""I4 : états du simulateur, droits, idempotence, isolation."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from vorpal.core.contracts import InvoiceDTO
from vorpal.core.contracts.dto import InvoiceLineDTO, PartyInfoDTO
from vorpal.core.errors import ComplianceError, NotFoundError
from vorpal.core.money import Currency
from vorpal.modules.dgi.api_facade import DgiSimulatorApi
from vorpal.modules.dgi.persistence import DGI_MIGRATIONS, SqlFiscalJournal, SqlOutboxRepository
from vorpal.modules.dgi.simulator import _simulator_tax_table

NOW = datetime(2026, 12, 29, 10, 0, tzinfo=UTC)


def invoice(number: str = "FAC-2026-000001", nif: str | None = "A1234567B", tax: str = "A") -> InvoiceDTO:
    party = {"rccm": "CD/LSH/RCCM/00-0-00000", "address": "Lubumbashi"}
    return InvoiceDTO(
        number=number,
        invoice_date=date(2026, 12, 29),
        seller=PartyInfoDTO(name="Vendeur", nif="A0000000X", **party),
        customer=PartyInfoDTO(name="Client", nif=nif, **party),
        lines=[
            InvoiceLineDTO(
                designation="Service", quantity=Decimal("1"), unit_price_ht=Decimal("100.00"),
                vat_rate=Decimal("0.16"), tax_group=tax, item_code="S1",
            )
        ],
        currency=Currency.USD,
        total_ht=Decimal("100.00"),
        total_vat=Decimal("16.00"),
        total_ttc=Decimal("116.00"),
    )


def make(tmp_path, name: str = "a") -> DgiSimulatorApi:
    engine = create_engine(f"sqlite:///{tmp_path / name}.db")
    DGI_MIGRATIONS[1](engine)
    factory = sessionmaker(bind=engine)
    return DgiSimulatorApi(
        tax_table=_simulator_tax_table(),
        outbox=SqlOutboxRepository(factory),
        journal=SqlFiscalJournal(factory),
        clock=lambda: NOW,
    )


def test_certified_is_idempotent_and_marked_as_simulation(tmp_path) -> None:
    api = make(tmp_path)
    first = api.submit(invoice(), cancelled=False, scenario="accept")
    assert first.status == "CERTIFIED"
    assert first.simulation_code is not None and first.simulation_code.startswith("SIMULATION-")
    assert api.submit(invoice(), cancelled=False, scenario="reject") == first
    assert api.retry(invoice(), cancelled=False, scenario="reject") == first
    assert len(api.entries()) == 1


def test_rejected_needs_explicit_retry(tmp_path) -> None:
    api = make(tmp_path)
    assert api.submit(invoice(), cancelled=False, scenario="reject").error_code == "SIMULATED_REJECTION"
    assert api.submit(invoice(), cancelled=False, scenario="accept").status == "REJECTED"
    assert api.retry(invoice(), cancelled=False, scenario="accept").status == "CERTIFIED"


def test_missing_customer_nif_is_rejected_then_fixed(tmp_path) -> None:
    api = make(tmp_path)
    assert api.submit(invoice(nif=None), cancelled=False, scenario="accept").error_code == "VALIDATION_FAILED"
    assert api.retry(invoice(), cancelled=False, scenario="accept").status == "CERTIFIED"


def test_outage_stays_queued_and_cancellation_wins(tmp_path) -> None:
    api = make(tmp_path)
    queued = api.submit(invoice(), cancelled=False, scenario="outage")
    assert queued.status == "RETRY" and queued.next_attempt_at is not None
    cancelled = api.retry(invoice(), cancelled=True, scenario="accept")
    assert (cancelled.status, cancelled.error_code) == ("REJECTED", "INVOICE_CANCELLED")


def test_recovery_after_crash_in_sent_state(tmp_path) -> None:
    api = make(tmp_path)
    api.submit(invoice(), cancelled=False, scenario="outage")
    entry = api._outbox.get("FAC-2026-000001")
    assert entry is not None
    entry.status = entry.invoice.status = type(entry.status).SENT
    api._outbox.save(entry)
    assert api.submit(invoice(), cancelled=False, scenario="accept").status == "CERTIFIED"


def test_errors_and_isolation(tmp_path) -> None:
    api, other = make(tmp_path, "a"), make(tmp_path, "b")
    with pytest.raises(ComplianceError) as refused:
        api.submit(invoice(tax="ZZ"), cancelled=False, scenario="accept")
    assert refused.value.code == "dgi_not_transmittable"
    with pytest.raises(ComplianceError):
        api.submit(invoice(), cancelled=True, scenario="accept")
    with pytest.raises(NotFoundError):
        api.retry(invoice(), cancelled=False, scenario="accept")
    api.submit(invoice(), cancelled=False, scenario="accept")
    assert other.entries() == []


# ---------------------------------------------------------------- parcours API (vrais gardes, vrais modules)
from fastapi import FastAPI  # noqa: E402
from sqlalchemy.orm import Session as Db  # noqa: E402

from tests.plateforme import api_world as aw  # noqa: E402
from tests.plateforme.api_helpers import assert_problem  # noqa: E402
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, READER_A, World, build_app  # noqa: E402
from tests.plateforme.d3_world import activate_sales  # noqa: E402
from tests.plateforme.test_api_ventes import Session, issued_invoice, key, make_invoice_from_scratch  # noqa: E402
from vorpal.plateforme.api.modules.dgi import router as dgi_router  # noqa: E402
from vorpal.plateforme.api.modules.ventes import router as ventes_router  # noqa: E402
from vorpal.plateforme.catalog import load_catalog  # noqa: E402
from vorpal.plateforme.control.models import Appartenance, Entreprise, Role  # noqa: E402
from vorpal.plateforme.control.users import create_user  # noqa: E402
from vorpal.plateforme.security.passwords import PasswordService  # noqa: E402

box = aw.box
strategy = aw.strategy
world = aw.world
SELLER = "vendeur_a@exemple.cd"  # dgi.view sans dgi.certify


@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    with Db(world.control) as db:
        for company_id in (world.company_a, world.company_b):
            company = db.get(Entreprise, company_id)
            assert company is not None
            company.modules_actifs = ["ventes", "dgi"]
        role = db.query(Role).filter_by(code="vendeur").one()
        user = create_user(
            db, email=SELLER, nom="vendeur", password=aw.GOOD_PASSWORD, hasher=PasswordService()
        )
        db.add(Appartenance(utilisateur_id=user.id, entreprise_id=world.company_a, role_id=role.id))
        db.commit()
    for company_id in (world.company_a, world.company_b):
        world.runtime.invalidate(company_id)
    return build_app(world, ventes_router, dgi_router)


def customer_id(s: Session, **extra: str) -> str:
    body = {"name": "Client DGI", "rccm": "CD/LSH/RCCM/1", "address": "Lubumbashi", **extra}
    response = s.post("/customers", body)
    assert response.status_code == 201, response.text
    return response.json()["partner"]["id"]


def test_api_certified_rejected_permissions_isolation(app: FastAPI) -> None:
    admin, seller, reader, beta = (Session(app, e) for e in (ADMIN_A, SELLER, READER_A, ADMIN_B))
    good = issued_invoice(admin, customer_id(admin, nif="A1234567B"))
    bad = issued_invoice(admin, customer_id(admin))

    assert_problem(reader.get("/dgi/entries"), 403, "permission_denied")
    assert seller.get("/dgi/entries").status_code == 200
    assert_problem(seller.post("/dgi/submissions", {"invoice_id": good["id"]}, key()), 403, "permission_denied")

    once = key()
    first = admin.post("/dgi/submissions", {"invoice_id": good["id"]}, once)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "CERTIFIED" and first.json()["simulator"] is True
    assert admin.post("/dgi/submissions", {"invoice_id": good["id"]}, once).json() == first.json()
    # La facture Ventes reste inchangée : rien ne doit la faire paraître certifiée.
    assert admin.get(f"/invoices/{good['id']}").json()["invoice"]["status"] == "VALIDATED"

    rejected = admin.post("/dgi/submissions", {"invoice_id": bad["id"]}, key()).json()
    assert (rejected["status"], rejected["error_code"]) == ("REJECTED", "VALIDATION_FAILED")
    again = admin.post(f"/dgi/entries/{rejected['serial_number']}/retry", {}, key())
    assert again.json()["status"] == "REJECTED"

    draft = make_invoice_from_scratch(admin, customer_id(admin, nif="A1"))
    assert_problem(
        admin.post("/dgi/submissions", {"invoice_id": draft["id"]}, key()), 422, "dgi_invoice_not_issued"
    )
    assert len(admin.get("/dgi/entries").json()["items"]) == 2
    assert beta.get("/dgi/entries").json()["items"] == []
    missing = beta.post("/dgi/submissions", {"invoice_id": good["id"]}, key())
    assert missing.status_code == 404, missing.text


def test_api_invoice_cancelled_while_waiting(app: FastAPI) -> None:
    admin = Session(app, ADMIN_A)
    invoice = issued_invoice(admin, customer_id(admin, nif="A1234567B"))
    queued = admin.post("/dgi/submissions", {"invoice_id": invoice["id"], "scenario": "outage"}, key()).json()
    assert queued["status"] == "RETRY"
    cancel = admin.post(f"/invoices/{invoice['id']}/cancel", {"reason": "Erreur"}, key())
    assert cancel.status_code in (200, 201), cancel.text
    after = admin.post(f"/dgi/entries/{queued['serial_number']}/retry", {}, key()).json()
    assert (after["status"], after["error_code"]) == ("REJECTED", "INVOICE_CANCELLED")


def test_dgi_is_never_activated_by_default() -> None:
    entry = next(e for e in load_catalog() if e.name == "dgi")
    assert entry.manual_activation is True
    assert [e.name for e in load_catalog() if e.manual_activation] == ["dgi"]
