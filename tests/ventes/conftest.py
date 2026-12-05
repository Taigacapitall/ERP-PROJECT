"""Fixture D3 `world` : module Ventes reel sur SQLite ou PostgreSQL (schema isole par test)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, event, text

from tests.ventes.d3_world import World, pg_url, start_world


@pytest.fixture(params=["sqlite", "postgresql"])
def world(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[World]:
    if request.param == "sqlite":
        eng = create_engine(f"sqlite:///{tmp_path / 'tenant.db'}")

        @event.listens_for(eng, "connect")
        def _fk(dbapi_connection: object, _record: object) -> None:
            cast(Any, dbapi_connection).execute("PRAGMA foreign_keys=ON")

        yield start_world(eng, "sqlite")
        eng.dispose()
        return
    url = pg_url()
    if url is None:
        pytest.skip("VORPAL_TEST_DATABASE_URL non definie (tests PostgreSQL ignores)")
    schema = f"t_{uuid.uuid4().hex[:12]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=10)
    yield start_world(eng, "postgresql")
    eng.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin.dispose()
