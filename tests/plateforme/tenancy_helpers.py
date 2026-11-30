"""Doublure SQLite de ``TenantStrategy`` : teste l'orchestration (reprise, états, mots de passe)
sans PostgreSQL. Le PostgreSQL réel est couvert par ``test_tenancy_postgres.py``."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from vorpal.plateforme.tenancy.strategy import TenantStrategy


class SqliteFileStrategy(TenantStrategy):
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.roles: dict[str, str] = {}
        self.databases: set[str] = set()
        self.calls: list[str] = []
        self.fail: dict[str, Exception] = {}  # méthode -> exception à lever UNE fois

    def _maybe_fail(self, method: str) -> None:
        exc = self.fail.pop(method, None)
        if exc is not None:
            raise exc

    def ensure_role(self, name: str, password: str) -> None:
        self.calls.append(f"ensure_role:{name}")
        self._maybe_fail("ensure_role")
        self.roles[name] = password

    def ensure_database(self, name: str, owner: str) -> None:
        self.calls.append(f"ensure_database:{name}")
        self._maybe_fail("ensure_database")
        if owner not in self.roles:
            raise RuntimeError("rôle propriétaire absent")
        self.databases.add(name)

    def connect(self, name: str, password: str) -> Engine:
        self.calls.append(f"connect:{name}")
        if self.roles.get(name) != password:
            raise PermissionError("accès refusé")
        if name not in self.databases:
            raise RuntimeError("base absente")
        return create_engine(f"sqlite:///{self.directory / (name + '.db')}")

    def drop(self, name: str) -> None:
        self.databases.discard(name)
        self.roles.pop(name, None)
        (self.directory / f"{name}.db").unlink(missing_ok=True)

    def count(self, prefix: str) -> int:
        return sum(1 for c in self.calls if c.startswith(prefix))
