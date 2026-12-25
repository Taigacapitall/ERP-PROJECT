"""PostgreSQL : instantané, comptages et ``pg_dump`` en flux (aucun dump en clair sur le disque)."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL


class PgToolError(Exception):
    """Outil PostgreSQL absent, incompatible ou en échec (message sans secret)."""


def connect(url: URL, database: str, *, autocommit: bool = True) -> psycopg.Connection[Any]:
    return psycopg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password,
        dbname=database, autocommit=autocommit, connect_timeout=10,
    )  # fmt: skip


def tool_major(tool: str) -> int:
    try:
        out = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        raise PgToolError(f"{tool} introuvable : installez le client PostgreSQL (16 ou plus).") from None
    found = re.search(r"\) (\d+)", out.stdout)
    if found is None:
        raise PgToolError(f"Version de {tool} illisible.")
    return int(found.group(1))


def list_tables(conn: psycopg.Connection[Any]) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT schemaname, tablename FROM pg_tables "
        "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2"
    ).fetchall()
    return [(str(s), str(t)) for s, t in rows]


@contextmanager
def snapshot(url: URL, database: str) -> Iterator[tuple[psycopg.Connection[Any], str]]:
    """Transaction en lecture seule dont l'instantané est partagé avec ``pg_dump``."""
    with connect(url, database) as conn:
        conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        row = conn.execute("SELECT pg_export_snapshot()").fetchone()
        assert row is not None
        try:
            yield conn, str(row[0])
        finally:
            conn.execute("ROLLBACK")


def describe(conn: psycopg.Connection[Any]) -> dict[str, Any]:
    """Version serveur, comptages par table et versions de schéma, dans l'instantané courant."""
    counts: dict[str, int] = {}
    for schema, table in list_tables(conn):
        row = conn.execute(
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
        ).fetchone()
        assert row is not None
        counts[f"{schema}.{table}"] = int(row[0])
    versions: dict[str, int] = {}
    if "public.vorpal_schema_versions" in counts:
        rows = conn.execute("SELECT module_name, version FROM public.vorpal_schema_versions").fetchall()
        versions = {str(m): int(v) for m, v in rows}
    return {
        "serveur_majeur": conn.info.server_version // 10000,
        "comptages": counts,
        "versions_schema": versions,
    }


def dump(tool: str, url: URL, database: str, snapshot_id: str, timeout: float) -> Iterator[bytes]:
    """``pg_dump -Fc`` sur la sortie standard. Lève si le code de sortie n'est pas 0."""
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "LC_ALL": "C",
        "PGHOST": url.host or "",
        "PGPORT": str(url.port or 5432),
        "PGUSER": url.username or "",
        "PGPASSWORD": str(url.password or ""),  # jamais dans les arguments
        "PGDATABASE": database,
        "PGCONNECT_TIMEOUT": "10",
    }
    env |= {k: v for k, v in os.environ.items() if k.startswith("VORPAL_PG_CONTAINER")}
    if "sslmode" in url.query:
        env["PGSSLMODE"] = str(url.query["sslmode"])
    command = [tool, "--format=custom", "--no-password", f"--snapshot={snapshot_id}"]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=errors)
        timed_out = threading.Event()

        def kill() -> None:
            timed_out.set()
            process.kill()

        watchdog = threading.Timer(timeout, kill)
        watchdog.start()
        try:
            assert process.stdout is not None
            while chunk := process.stdout.read(1 << 20):
                yield chunk
            code = process.wait()
        finally:
            watchdog.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdout is not None:
                process.stdout.close()
        if timed_out.is_set():
            raise PgToolError(f"pg_dump interrompu après {timeout:.0f} s.")
        if code != 0:
            errors.seek(0)
            detail = errors.read(2000).decode("utf-8", "replace")
            raise PgToolError(f"pg_dump a échoué (code {code}) : {detail}")
