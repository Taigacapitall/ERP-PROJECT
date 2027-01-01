"""Session 1, correction 1 : un poste révoqué perd ses sessions, ses connexions et ses écritures."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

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
    login,
    new_client,
)
from tests.plateforme.test_c7_api import connect
from tests.plateforme.test_j6_licence import key as licence_key
from vorpal.plateforme.api.routes import licence as routes
from vorpal.plateforme.control.models import Appareil
from vorpal.plateforme.control.models import Session as SessionModel

box = aw.box
strategy = aw.strategy
world = aw.world
key = licence_key
pytestmark = pytest.mark.usefixtures("key")  # sans clé de signature, aucun poste n'est enregistré

DEVICE = "bureau-" + "b" * 32
OTHER = "bureau-" + "c" * 32
HEADER = "X-Vorpal-Poste"
TARGET = f"/api/v1/licence/appareils/{DEVICE}/revoke"
NOTE = {"texte": "saisie"}


def desktop(app: Any, email: str, device: str = DEVICE, **extra: Any) -> tuple[TestClient, str]:
    """La coque bureau : l'identifiant du poste part avec CHAQUE requête, dès la connexion."""
    client = new_client(app)
    client.headers[HEADER] = device
    response = login(client, email, **extra)
    assert response.status_code == 200, response.text
    return client, response.json()["csrf_token"]


def enrol(client: TestClient, device: str = DEVICE) -> None:
    assert client.get(f"/api/v1/licence?appareil={device}").status_code == 200


def revoke(app: Any) -> None:
    admin, csrf = connect(app, ADMIN_A)
    response = admin.post(TARGET, headers=csrf_headers(csrf))
    assert response.status_code == 200, response.text


def live_sessions(world: World, device: str) -> int:
    with Session(world.control) as db:
        return db.query(SessionModel).filter_by(poste_id=device, revoque_le=None).count()


def test_login_binds_the_session_to_the_device(world: World) -> None:
    desktop(build_app(world, routes.router), ADMIN_A)
    assert live_sessions(world, DEVICE) == 1


def test_revocation_closes_sessions_and_refuses_writes_and_logins(world: World) -> None:
    app = build_app(world, routes.router)
    poste, csrf = desktop(app, ADMIN_A)
    enrol(poste)
    other, other_csrf = desktop(app, ADMIN_A, device=OTHER)
    assert poste.post("/api/v1/notes", json=NOTE, headers=csrf_headers(csrf)).status_code == 201
    revoke(app)
    assert live_sessions(world, DEVICE) == 0
    assert_problem(
        poste.post("/api/v1/notes", json=NOTE, headers=csrf_headers(csrf)), 403, "device_revoked"
    )
    assert_problem(poste.get("/api/v1/auth/me"), 403, "device_revoked")
    assert_problem(login(new_client_for(app, DEVICE), ADMIN_A), 403, "device_revoked")
    # Un autre poste du même compte n'est pas touché.
    assert other.post("/api/v1/notes", json=NOTE, headers=csrf_headers(other_csrf)).status_code == 201


def new_client_for(app: Any, device: str) -> TestClient:
    client = new_client(app)
    client.headers[HEADER] = device
    return client


def test_another_user_cannot_log_in_on_a_revoked_device(world: World) -> None:
    app = build_app(world, routes.router)
    poste, _ = desktop(app, ADMIN_A)
    enrol(poste)
    revoke(app)
    assert_problem(login(new_client_for(app, DEVICE), READER_A), 403, "device_revoked")
    # Un mot de passe faux ne révèle rien sur le poste.
    assert_problem(
        login(new_client_for(app, DEVICE), READER_A, password="x" * 20), 401, "invalid_credentials"
    )


def test_a_bound_session_stays_refused_without_the_header(world: World) -> None:
    """Identifiant retiré après la connexion : la session reste fermée."""
    app = build_app(world, routes.router)
    poste, csrf = desktop(app, ADMIN_A)
    enrol(poste)
    revoke(app)
    del poste.headers[HEADER]
    assert_problem(
        poste.post("/api/v1/notes", json=NOTE, headers=csrf_headers(csrf)), 403, "device_revoked"
    )


def test_a_session_opened_without_header_is_bound_by_the_first_marked_request(world: World) -> None:
    """Session ouverte avant la correction : la première requête portant l'en-tête la rattache."""
    app = build_app(world, routes.router)
    poste, csrf = connect(app, ADMIN_A)
    poste.headers[HEADER] = DEVICE
    enrol(poste)
    assert live_sessions(world, DEVICE) == 1
    revoke(app)
    del poste.headers[HEADER]
    assert_problem(
        poste.post("/api/v1/notes", json=NOTE, headers=csrf_headers(csrf)), 403, "device_revoked"
    )


def test_revocation_of_one_company_leaves_the_other(world: World) -> None:
    app = build_app(world, routes.router)
    poste, _ = desktop(app, ADMIN_A)
    enrol(poste)
    revoke(app)
    beta, csrf = desktop(app, ADMIN_B)
    assert beta.post("/api/v1/notes", json=NOTE, headers=csrf_headers(csrf)).status_code == 201
    multi, multi_csrf = desktop(app, MULTI, entreprise="beta")
    assert_problem(
        multi.post(
            "/api/v1/auth/company", json={"entreprise": "acme"}, headers=csrf_headers(multi_csrf)
        ),
        403,
        "device_revoked",
    )


def test_the_web_trusted_device_path_cannot_reactivate_a_desktop(world: World) -> None:
    app = build_app(world, routes.router)
    poste, _ = desktop(app, ADMIN_A)
    enrol(poste)
    revoke(app)
    login(new_client(app), ADMIN_A, device_id=DEVICE, trust_device=True)
    with Session(world.control) as db:
        rows = db.query(Appareil).filter_by(device_id=DEVICE).all()
        assert rows and all(row.revoque_le is not None for row in rows)
