"""J6 : jeton de licence côté serveur."""

from __future__ import annotations

import base64
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy.orm import Session

from scripts import j6_licence
from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    MULTI,
    READER_A,
    World,
    build_app,
    csrf_headers,
)
from tests.plateforme.test_c7_api import connect, put
from vorpal.plateforme.api.routes import licence as routes
from vorpal.plateforme.control.models import Appareil, JournalControle
from vorpal.plateforme.tenancy import licence

box = aw.box
strategy = aw.strategy
world = aw.world

DEVICE = "bureau-" + "a" * 32
URL = f"/api/v1/licence?appareil={DEVICE}"


def claims(token: str, key: Ed25519PrivateKey) -> dict[str, Any]:
    body, signature = token.split(".")
    pad = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))  # noqa: E731
    key.public_key().verify(pad(signature), body.encode())
    result: dict[str, Any] = json.loads(pad(body))
    return result


@pytest.fixture
def key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ed25519PrivateKey:
    path = tmp_path / "cle.pem"
    assert j6_licence.keygen(path) == 0
    assert j6_licence.keygen(path) == 1, "jamais d'écrasement"
    monkeypatch.setenv(licence.KEY_FILE_ENV, str(path))
    loaded = serialization.load_pem_private_key(path.read_bytes(), password=None)
    assert isinstance(loaded, Ed25519PrivateKey)
    return loaded


def test_expiry_never_passes_the_due_day() -> None:
    issued = datetime(2026, 1, 1, 12, tzinfo=UTC)
    assert licence.expiry(issued, 7, None) == datetime(2026, 1, 8, 12, tzinfo=UTC)
    assert licence.expiry(issued, 7, date(2026, 1, 2)) == datetime(2026, 1, 3, tzinfo=UTC)
    assert licence.offline_days({licence.DAYS_ENV: "999"}) == 31
    assert licence.offline_days({licence.DAYS_ENV: "x"}) == 7


def test_keygen_refuses_the_repository() -> None:
    assert j6_licence.keygen(j6_licence.REPOSITORY / "cle.pem") == 1
    assert not (j6_licence.REPOSITORY / "cle.pem").exists()


def test_token_is_signed_and_bound_to_company_and_device(world: World, key: Ed25519PrivateKey) -> None:
    client, _ = connect(build_app(world, routes.router), ADMIN_A)
    response = client.get(URL)
    assert response.status_code == 200, response.text
    found = claims(response.json()["jeton"], key)
    assert (found["ent"], found["dev"], found["statut"]) == (world.company_a, DEVICE, "ok")
    assert found["exp"] > found["iat"]


def test_grace_gives_a_read_only_token(world: World, key: Ed25519PrivateKey) -> None:
    put(world, world.company_a, "grace")
    client, _ = connect(build_app(world, routes.router), ADMIN_A)
    assert claims(client.get(URL).json()["jeton"], key)["statut"] == "lecture_seule"


def test_suspended_company_gets_no_token(world: World, key: Ed25519PrivateKey) -> None:
    put(world, world.company_a, "suspendu")
    client, _ = connect(build_app(world, routes.router), ADMIN_A)
    assert_problem(client.get(URL), 403, "company_suspended")


def test_revoked_device_gets_a_revoked_token(world: World, key: Ed25519PrivateKey) -> None:
    client, _ = connect(build_app(world, routes.router), ADMIN_A)
    assert client.get(URL).status_code == 200
    with Session(world.control) as db:
        row = db.query(Appareil).filter_by(device_id=DEVICE).one()
        row.revoque_le = datetime.now(UTC)
        db.commit()
    assert claims(client.get(URL).json()["jeton"], key)["statut"] == "revoque"


def test_without_a_server_key_nothing_is_signed(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(licence.KEY_FILE_ENV, raising=False)
    client, _ = connect(build_app(world, routes.router), ADMIN_A)
    assert_problem(client.get(URL), 503, "licence_unavailable")


def test_admin_revokes_a_device_with_audit(world: World, key: Ed25519PrivateKey) -> None:
    client, csrf = connect(build_app(world, routes.router), ADMIN_A)
    assert client.get(URL).status_code == 200
    listed = client.get("/api/v1/licence/appareils").json()["items"]
    assert [item["appareil"] for item in listed] == [DEVICE]
    assert listed[0]["revoque_le"] is None
    target = f"/api/v1/licence/appareils/{DEVICE}/revoke"
    for _ in range(2):  # rejeu sans effet ni seconde trace
        response = client.post(target, headers=csrf_headers(csrf))
        assert response.status_code == 200, response.text
    assert claims(client.get(URL).json()["jeton"], key)["statut"] == "revoque"
    with Session(world.control) as db:
        assert db.query(JournalControle).filter_by(action="device.revoke").count() == 1


def test_revocation_is_isolated_and_needs_the_permission(
    world: World, key: Ed25519PrivateKey
) -> None:
    app = build_app(world, routes.router)
    admin_a, _ = connect(app, ADMIN_A)
    assert admin_a.get(URL).status_code == 200
    target = f"/api/v1/licence/appareils/{DEVICE}/revoke"
    admin_b, csrf_b = connect(app, ADMIN_B)
    assert admin_b.get("/api/v1/licence/appareils").json()["items"] == []
    assert_problem(
        admin_b.post(target, headers=csrf_headers(csrf_b)), 404, "device_not_found"
    )
    reader, csrf_r = connect(app, READER_A)
    assert_problem(reader.get("/api/v1/licence/appareils"), 403, "permission_denied")
    assert_problem(reader.post(target, headers=csrf_headers(csrf_r)), 403, "permission_denied")
    assert claims(admin_a.get(URL).json()["jeton"], key)["statut"] == "ok"


def test_a_device_used_by_a_shared_account_is_not_revoked_from_one_company(
    world: World, key: Ed25519PrivateKey
) -> None:
    app = build_app(world, routes.router)
    shared, _ = connect(app, MULTI, entreprise="acme")
    assert shared.get(URL).status_code == 200
    admin, csrf = connect(app, ADMIN_A)
    target = f"/api/v1/licence/appareils/{DEVICE}/revoke"
    assert_problem(admin.post(target, headers=csrf_headers(csrf)), 409, "user_shared")
