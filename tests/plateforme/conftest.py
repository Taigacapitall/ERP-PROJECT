"""Fixtures partagées de la base de contrôle (SQLite et PostgreSQL), reprises de B1."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Appartenance, Entreprise, Role, Utilisateur
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security.passwords import Argon2Params, PasswordService
from vorpal.plateforme.security.sessions import SessionService


def _pg_url() -> str | None:
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    return url.replace("postgresql://", "postgresql+psycopg://", 1) if url else None


@pytest.fixture(params=["sqlite", "postgresql"])
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    if request.param == "sqlite":
        eng = create_engine(f"sqlite:///{tmp_path / 'control.db'}")

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_connection: Any, _record: Any) -> None:
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

        yield eng
        eng.dispose()
        return
    url = _pg_url()
    if url is None:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    yield eng
    eng.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin.dispose()


@pytest.fixture
def migrated(engine: Engine) -> Engine:
    migrate.upgrade(engine)
    return engine


@pytest.fixture
def db(migrated: Engine) -> Iterator[Session]:
    with Session(migrated) as session:
        yield session
        session.rollback()


# -- B4 : horloge, services et jeu de données communs ---------------------------------------------
GOOD_PASSWORD = "k7!rT9#wXz2$Qm4n"


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> datetime:
        self.now += timedelta(**kwargs)
        return self.now


@dataclass
class World:
    user: Utilisateur
    entreprise: Entreprise


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def hasher() -> PasswordService:
    return PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))


@pytest.fixture
def sessions(clock: FakeClock) -> SessionService:
    return SessionService(clock=clock)


@pytest.fixture
def world(db: Session, hasher: PasswordService) -> World:
    company = Entreprise(slug="acme", nom="ACME", statut="active")
    db.add(company)
    db.flush()
    role = Role(entreprise_id=company.id, code="admin", nom="Admin", permissions=[])
    db.add(role)
    user = create_user(db, email="a@exemple.cd", nom="A", password=GOOD_PASSWORD, hasher=hasher)
    db.add(Appartenance(utilisateur_id=user.id, entreprise_id=company.id, role_id=role.id))
    db.flush()
    return World(user=user, entreprise=company)
