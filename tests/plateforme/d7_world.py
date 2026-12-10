"""Monde de test D7 : bases d'entreprise SQLite ou PostgreSQL (schéma isolé) avec le journal des changements.

Deux fixtures, toutes deux paramétrées sur les DEUX moteurs :

- ``shaped`` : tables de même FORME que les tables Ventes (id, version, updated_at, deleted_at) pour tester le
  mécanisme (ordre, atomicité, compactage…) sans dépendre du domaine Ventes ;
- ``ventes`` : le VRAI module Ventes (via ``tests.ventes.d3_world``) avec le suivi posé par la Plateforme.

``shaped_pg`` est ``shaped`` limité à PostgreSQL (concurrence réelle).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import DateTime, bindparam, create_engine, event, text
from sqlalchemy.engine import Engine

from vorpal.plateforme.audit.changes import (
    ChangeEntry,
    install_change_tracking,
    load_entities,
    read_changes,
)
from vorpal.plateforme.audit.schema import apply_schema

TABLES = {e.entity_type: e.table for e in load_entities()}
ALL_TYPES = list(TABLES)


def pg_url() -> str | None:
    import os

    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    return url.replace("postgresql://", "postgresql+psycopg://", 1) if url else None


def _stamp() -> Any:
    return bindparam("now", datetime.now(UTC), type_=DateTime(timezone=True))


@dataclass
class Shaped:
    """Base d'entreprise (schéma Plateforme v2) avec des tables de la forme des tables Ventes."""

    engine: Engine
    dialect: str

    # -- écritures qui imitent les dépôts Ventes (parent + bump de version) ---------------------------------
    def insert(self, kind: str, row_id: str, *, conn: Any = None) -> None:
        sql = text(
            f"INSERT INTO {TABLES[kind]} (id, name, version, updated_at) VALUES (:i, 'x', 1, :now)"
        ).bindparams(_stamp())
        self._run(sql, {"i": row_id}, conn)

    def save(self, kind: str, row_id: str, *, delete: bool = False, conn: Any = None) -> None:
        """Comme ``save`` des dépôts : fusion des colonnes PUIS ``bump_version`` (deux UPDATE, UNE transaction)."""
        if conn is None:
            with self.engine.begin() as own:
                self.save(kind, row_id, delete=delete, conn=own)
            return
        self._run(text(f"UPDATE {TABLES[kind]} SET name = 'y' WHERE id = :i"), {"i": row_id}, conn)
        sql = text(
            f"UPDATE {TABLES[kind]} SET version = version + 1, updated_at = :now, "
            "deleted_at = CASE WHEN :d THEN :now ELSE deleted_at END WHERE id = :i"
        ).bindparams(_stamp())
        self._run(sql, {"i": row_id, "d": delete}, conn)

    def hard_delete(self, kind: str, row_id: str) -> None:
        self._run(text(f"DELETE FROM {TABLES[kind]} WHERE id = :i"), {"i": row_id}, None)

    def _run(self, sql: Any, params: dict[str, Any], conn: Any) -> None:
        if conn is not None:
            conn.execute(sql, params)
            return
        with self.engine.begin() as own:
            own.execute(sql, params)

    def db_version(self, kind: str, row_id: str) -> int | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(f"SELECT version FROM {TABLES[kind]} WHERE id = :i"), {"i": row_id}
            ).first()
        return None if row is None else int(row[0])


def entries(engine: Engine, types: list[str] | None = None) -> list[ChangeEntry]:
    """Tout le journal visible, dans l'ordre de ``seq``."""
    return list(read_changes(engine, after=0, types=types or ALL_TYPES, limit=100_000).entries)


def latest(items: list[ChangeEntry]) -> dict[tuple[str, str], ChangeEntry]:
    """Dernière entrée (plus grand ``seq``) de chaque entité."""
    out: dict[tuple[str, str], ChangeEntry] = {}
    for entry in items:
        out[(entry.entity_type, entry.entity_id)] = entry
    return out


def _shaped_ddl(engine: Engine) -> None:
    stamp = "TIMESTAMPTZ" if engine.dialect.name == "postgresql" else "DATETIME"
    with engine.begin() as conn:
        for table in TABLES.values():
            conn.execute(
                text(
                    f"CREATE TABLE {table} (id VARCHAR(64) PRIMARY KEY, name VARCHAR(50), "
                    f"version INTEGER NOT NULL DEFAULT 1, updated_at {stamp} NOT NULL, deleted_at {stamp})"
                )
            )
        conn.execute(
            text(
                "CREATE TABLE ventes_invoice_lines (invoice_id VARCHAR(64) NOT NULL REFERENCES "
                "ventes_invoices (id), position INTEGER NOT NULL, label VARCHAR(50), "
                "PRIMARY KEY (invoice_id, position))"
            )
        )


def _sqlite_engine(path: Path) -> Engine:
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection: object, _record: object) -> None:
        cast(Any, dbapi_connection).execute("PRAGMA foreign_keys=ON")

    return engine


def _pg_engine() -> tuple[Engine, Callable[[], None]]:
    url = pg_url()
    if url is None:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=12)

    def cleanup() -> None:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()

    return engine, cleanup


def make_shaped(engine: Engine, *, track: bool = True) -> Shaped:
    apply_schema(engine)
    _shaped_ddl(engine)
    if track:
        install_change_tracking(engine)
    return Shaped(engine, engine.dialect.name)


@pytest.fixture(params=["sqlite", "postgresql"])
def shaped(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Shaped]:
    if request.param == "sqlite":
        engine = _sqlite_engine(tmp_path / "tenant.db")
        yield make_shaped(engine)
        engine.dispose()
        return
    engine, cleanup = _pg_engine()
    yield make_shaped(engine)
    cleanup()


@pytest.fixture
def shaped_pg() -> Iterator[Shaped]:
    engine, cleanup = _pg_engine()
    yield make_shaped(engine)
    cleanup()


@pytest.fixture(params=["sqlite", "postgresql"])
def bare(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Shaped]:
    """Base avec tables et schéma v2 mais SANS suivi posé (pour tester ``install_change_tracking``)."""
    if request.param == "sqlite":
        engine = _sqlite_engine(tmp_path / "tenant.db")
        yield make_shaped(engine, track=False)
        engine.dispose()
        return
    engine, cleanup = _pg_engine()
    yield make_shaped(engine, track=False)
    cleanup()


# -- le vrai module Ventes -----------------------------------------------------------------------------------
@pytest.fixture(params=["sqlite", "postgresql"])
def ventes(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    """``tests.ventes.d3_world.World`` avec le schéma Plateforme v2 et le suivi des changements posé."""
    from tests.ventes.d3_world import start_world

    cleanup: Callable[[], None] | None = None
    if request.param == "sqlite":
        engine = _sqlite_engine(tmp_path / "tenant.db")
    else:
        engine, cleanup = _pg_engine()
    apply_schema(engine)
    world = start_world(engine, request.param)  # installe les tables Ventes (comme TenantRuntime)
    install_change_tracking(engine)
    yield world
    engine.dispose()
    if cleanup is not None:
        cleanup()
