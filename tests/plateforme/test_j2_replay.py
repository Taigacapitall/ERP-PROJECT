"""J2 (ADR-043) : après expiration de la clé d'idempotence, le serveur refuse l'identifiant déjà utilisé."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import delete

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import ADMIN_A, World, build_app
from tests.plateforme.d3_world import activate_sales
from tests.plateforme.test_d3_api import Session, walk
from vorpal.plateforme.api.modules.ventes import router as ventes_router
from vorpal.plateforme.control.models import CleIdempotence

box = aw.box
strategy = aw.strategy
world = aw.world


@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    return build_app(world, ventes_router)  # la vraie API : lecture par identifiant des trois entités


@pytest.fixture
def admin(app: FastAPI) -> Session:
    return Session(app, ADMIN_A)


def expire_keys(world: World) -> None:
    """Équivaut à la purge des clés après 24 h."""
    with world.control.begin() as connection:
        connection.execute(delete(CleIdempotence))


def twice(admin: Session, world: World, path: str, body: dict[str, Any]) -> Any:
    headers = {"Idempotency-Key": str(uuid.uuid4())}
    first = admin.post(path, body, headers)
    assert first.status_code == 201, first.text
    expire_keys(world)
    second = admin.post(path, body, headers)
    assert 400 <= second.status_code < 500, second.text
    assert admin.get(f"{path}/{body['id']}").status_code == 200
    assert len(walk(admin, path)) == 1
    return second


def customer(admin: Session) -> str:
    identifier = str(uuid.uuid4())
    assert admin.post("/customers", {"id": identifier, "name": "Alpha"}).status_code == 201
    return identifier


LINE = {"designation": "Service", "quantity": "1", "unit_price_ht": "10.00"}


def test_customer_replay_after_expiry(admin: Session, world: World) -> None:
    refused = twice(admin, world, "/customers", {"id": str(uuid.uuid4()), "name": "Alpha"})
    assert refused.status_code == 409 and refused.json()["code"] == "duplicate_id"


def test_draft_replay_after_expiry(admin: Session, world: World) -> None:
    body = {"id": str(uuid.uuid4()), "customer_id": customer(admin), "due_date": "2027-01-31", "lines": [LINE]}
    refused = twice(admin, world, "/invoices", body)
    assert refused.status_code == 409 and refused.json()["code"] == "duplicate_id"


@pytest.mark.parametrize("reference", [None, "REF-1"])
def test_payment_replay_after_expiry(admin: Session, world: World, reference: str | None) -> None:
    body = {
        "id": str(uuid.uuid4()),
        "customer_id": customer(admin),
        "amount": "10.00",
        "currency": "USD",
        "method": "CASH",
        "reference": reference,
    }
    # Avec une référence, le refus vient d'elle avant l'identifiant : le client relit donc par identifiant.
    assert twice(admin, world, "/payments", body).status_code == 409


def test_deleted_draft_is_not_recreated(admin: Session, world: World) -> None:
    body = {"id": str(uuid.uuid4()), "customer_id": customer(admin), "due_date": "2027-01-31", "lines": [LINE]}
    created = admin.post("/invoices", body, {"Idempotency-Key": "j2-deleted"})
    assert created.status_code == 201
    assert admin.delete(f"/invoices/{body['id']}", {"If-Match": created.headers["ETag"]}).status_code in (200, 204)
    expire_keys(world)
    assert admin.post("/invoices", body, {"Idempotency-Key": "j2-deleted"}).status_code == 409
    assert walk(admin, "/invoices") == []
