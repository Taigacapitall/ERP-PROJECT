"""Monde d'essai de la brique D2 : base de contrôle migrée, DEUX entreprises (acme, beta) servies par
la vraie chaîne C3 (``TenantRuntime``), utilisateurs, rôles par défaut (B6) et routes d'essai gardées.

Les fixtures (``world``, ``box``, ``strategy``) s'importent dans les modules de test avec
``# noqa: F401`` ; les assistants (``build_app``, ``new_client``, ``login_ok``...) servent à tous.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock
from tests.plateforme.test_runtime import (
    RecordingStrategy,
    add_light_company,
    make_runtime,
)
from vorpal.plateforme.api.composition import create_secured_app
from vorpal.plateforme.api.deps import (
    Access,
    ApiServices,
    require_company,
    require_permission,
)
from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Appartenance, Role
from vorpal.plateforme.control.users import create_user, create_user_with_temporary_password
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.rbac import (
    install_default_roles,
    known_permissions,
    load_default_roles,
)
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.security.sessions import SessionService
from vorpal.plateforme.security.totp import TotpService
from vorpal.plateforme.settings import ApiSettings
from vorpal.plateforme.tenancy.runtime import TenantRuntime

LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
BASE_URL = "https://testserver"  # le cookie __Host- est Secure : il ne voyage qu'en HTTPS
NEW_PASSWORD = "Zq8!vLr4#Tn2wKp9"

ADMIN_A = "admin_a@exemple.cd"  # administrateur de acme
READER_A = "reader_a@exemple.cd"  # lecteur de acme (ventes.view, pas ventes.create)
NOBODY_A = "nobody_a@exemple.cd"  # membre de acme avec un rôle SANS permission
ADMIN_B = "admin_b@exemple.cd"  # administrateur de beta
MULTI = "multi@exemple.cd"  # lecteur de acme ET administrateur de beta
TEMP = "temp@exemple.cd"  # administrateur de acme, mot de passe temporaire

NOTE_A, TEXT_A = "note-a", "secret de acme"
NOTE_B, TEXT_B = "note-b", "secret de beta"

READ = require_permission("ventes.view")
CREATE = require_permission("ventes.create")
COMPANY = require_company()


@dataclass
class World:
    control: Engine
    runtime: TenantRuntime
    services: ApiServices
    clock: FakeClock
    company_a: str
    company_b: str
    temp_password: str


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> RecordingStrategy:
    return RecordingStrategy(tmp_path)


def _seed_notes(runtime: TenantRuntime, entreprise_id: str, note_id: str, contenu: str) -> None:
    with runtime.acquire(entreprise_id) as tenant, tenant.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, texte TEXT NOT NULL)"))
        conn.execute(text("INSERT INTO notes (id, texte) VALUES (:i, :t)"), {"i": note_id, "t": contenu})


@pytest.fixture
def world(
    migrated: Engine,
    strategy: RecordingStrategy,
    box: SecretBox,
    clock: FakeClock,
    hasher: PasswordService,
) -> Iterator[World]:
    company_a = add_light_company(migrated, strategy, box, "acme")
    company_b = add_light_company(migrated, strategy, box, "beta")
    runtime = make_runtime(migrated, strategy, box, clock)
    entries = load_catalog()
    with Session(migrated) as db:
        roles = install_default_roles(db, load_default_roles(known_permissions(entries)))
        empty = Role(entreprise_id=company_a, code="sans_droit", nom="Sans droit", permissions=[])
        db.add(empty)
        db.flush()

        def member(email: str, entreprise_id: str, role_id: str) -> None:
            user = create_user(db, email=email, nom=email.split("@")[0], password=GOOD_PASSWORD, hasher=hasher)
            link(user.id, entreprise_id, role_id)

        def link(user_id: str, entreprise_id: str, role_id: str) -> None:
            db.add(Appartenance(utilisateur_id=user_id, entreprise_id=entreprise_id, role_id=role_id))

        admin, reader = roles["administrateur"].id, roles["lecteur"].id
        member(ADMIN_A, company_a, admin)
        member(READER_A, company_a, reader)
        member(NOBODY_A, company_a, empty.id)
        member(ADMIN_B, company_b, admin)
        multi = create_user(db, email=MULTI, nom="multi", password=GOOD_PASSWORD, hasher=hasher)
        link(multi.id, company_a, reader)
        link(multi.id, company_b, admin)
        temp, temp_password = create_user_with_temporary_password(
            db, email=TEMP, nom="temp", hasher=hasher
        )
        link(temp.id, company_a, admin)
        db.commit()
    _seed_notes(runtime, company_a, NOTE_A, TEXT_A)
    _seed_notes(runtime, company_b, NOTE_B, TEXT_B)
    services = ApiServices.create(
        control_engine=migrated,
        runtime=runtime,
        hasher=hasher,
        entries=entries,
        sessions=SessionService(clock=clock),
        totp=TotpService(box, clock=clock),
    )
    yield World(migrated, runtime, services, clock, company_a, company_b, temp_password)
    runtime.close()


# -- routes d'essai : de vraies routes gardées par les vraies dépendances de D2 ---------------------
class NoteIn(BaseModel):
    texte: str = Field(min_length=1, max_length=200)


def notes_router() -> APIRouter:
    router = APIRouter(tags=["Essai"])

    @router.get("/notes/{note_id}")
    def read_note(note_id: str, access: Annotated[Access, Depends(READ)]) -> dict[str, str]:
        with access.tenant.engine.connect() as conn:
            row = conn.execute(
                text("SELECT id, texte FROM notes WHERE id = :i"), {"i": note_id}
            ).one_or_none()
        if row is None:
            raise ApiError(404, "note_not_found", "Note introuvable.")
        return {"id": row.id, "texte": row.texte}

    @router.post("/notes", status_code=201)
    def create_note(body: NoteIn, access: Annotated[Access, Depends(CREATE)]) -> dict[str, str]:
        note_id = f"n-{uuid.uuid4().hex[:12]}"
        with access.tenant.engine.begin() as conn:
            conn.execute(
                text("INSERT INTO notes (id, texte) VALUES (:i, :t)"), {"i": note_id, "t": body.texte}
            )
        return {"id": note_id, "texte": body.texte}

    @router.get("/whoami")
    def whoami(access: Annotated[Access, Depends(COMPANY)]) -> dict[str, str]:
        return {"slug": access.tenant.slug, "role": access.user.roles[0].name}

    return router


# -- assistants ---------------------------------------------------------------------------------------
def build_app(world: World, *extra: APIRouter) -> FastAPI:
    return create_secured_app(world.services, ApiSettings(), routers=[notes_router(), *extra])


def new_client(app: FastAPI) -> TestClient:
    """Un client = un navigateur (son propre pot de cookies)."""
    return TestClient(app, base_url=BASE_URL, raise_server_exceptions=False)


def login(client: TestClient, email: str, password: str = GOOD_PASSWORD, **extra: Any) -> Response:
    return client.post(LOGIN, json={"email": email, "password": password, **extra})


def login_ok(client: TestClient, email: str, password: str = GOOD_PASSWORD, **extra: Any) -> str:
    """Connexion réussie ; renvoie le jeton CSRF."""
    response = login(client, email, password, **extra)
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    assert isinstance(csrf, str) and csrf
    return csrf


def csrf_headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}
