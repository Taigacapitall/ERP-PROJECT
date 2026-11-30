"""Stratégie d'isolation d'une entreprise (brique C2, cahier v1.1 §5.1).

``TenantStrategy`` cache le choix d'isolation : une base PostgreSQL et un rôle dédiés par entreprise
(``PostgresDedicatedStrategy``, par défaut). Un schéma par entreprise pourra s'ajouter plus tard sans
toucher aux modules ni au provisionnement.

Sécurité du DDL : ``CREATE ROLE`` et ``CREATE DATABASE`` n'acceptent pas de paramètres liés. Les noms
sont validés strictement (``validate_identifier``) puis échappés par ``psycopg.sql.Identifier`` ; les
valeurs par ``psycopg.sql.Literal``. Aucune f-string n'entre dans une requête.

Limite connue : PostgreSQL peut écrire une instruction ``CREATE ROLE ... PASSWORD`` dans ses journaux
si ``log_statement`` vaut ``ddl`` ou ``all`` : à ne pas activer en production (voir G6).
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.pool import NullPool

from vorpal.core.errors import ValidationError

IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_FORBIDDEN_NAMES = frozenset({"postgres", "public", "template0", "template1"})
DEFAULT_CONNECTION_LIMIT = 6  # 4 connexions + 2 de débordement (cahier v1.1 §5.1)


def validate_identifier(name: str) -> str:
    """Nom de rôle ou de base : minuscules, chiffres, ``_``, 63 caractères au plus."""
    if (
        not IDENTIFIER_PATTERN.fullmatch(name)
        or name.startswith("pg_")
        or name in _FORBIDDEN_NAMES
    ):
        raise ValidationError("Nom de base ou de rôle invalide.", code="invalid_identifier")
    return name


class TenantStrategy(ABC):
    """Crée, ouvre et supprime l'espace isolé d'une entreprise. Toutes les méthodes sont idempotentes."""

    @abstractmethod
    def ensure_role(self, name: str, password: str) -> None:
        """Crée le rôle de l'entreprise, ou le remet à l'état voulu (mot de passe compris)."""

    @abstractmethod
    def ensure_database(self, name: str, owner: str) -> None:
        """Crée la base dédiée (propriétaire : le rôle de l'entreprise, accès fermé aux autres)."""

    @abstractmethod
    def connect(self, name: str, password: str) -> Engine:
        """Moteur SQLAlchemy connecté EN TANT QUE rôle de l'entreprise (sans pool durable)."""

    @abstractmethod
    def drop(self, name: str) -> None:
        """Supprime base puis rôle s'ils existent (tests, reprise manuelle, cycle de vie C6)."""


class PostgresDedicatedStrategy(TenantStrategy):
    """Base PostgreSQL et rôle dédiés. L'URL d'administration vient de la configuration."""

    def __init__(
        self, admin_url: str, connection_limit: int = DEFAULT_CONNECTION_LIMIT
    ) -> None:
        url = make_url(admin_url)
        if not url.drivername.startswith("postgresql"):
            raise ValidationError("L'URL d'administration doit être PostgreSQL.")
        if connection_limit < 1:
            raise ValidationError("La limite de connexions doit être positive.")
        self._url = url
        self._limit = connection_limit

    def __repr__(self) -> str:  # jamais le mot de passe de l'administrateur
        return f"PostgresDedicatedStrategy(host={self._url.host!r}, port={self._url.port!r})"

    def _admin(self) -> psycopg.Connection[Any]:
        u = self._url
        return psycopg.connect(
            host=u.host,
            port=u.port,
            user=u.username,
            password=u.password,
            dbname=u.database,
            autocommit=True,  # CREATE DATABASE ne tourne pas dans une transaction
        )

    def ensure_role(self, name: str, password: str) -> None:
        name = validate_identifier(name)
        with self._admin() as conn:
            row = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
            verb = "ALTER" if row is not None else "CREATE"
            conn.execute(
                sql.SQL(
                    "{verb} ROLE {role} WITH LOGIN PASSWORD {pw} NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT {lim}"
                ).format(
                    verb=sql.SQL(verb),
                    role=sql.Identifier(name),
                    pw=sql.Literal(password),
                    lim=sql.Literal(self._limit),
                )
            )

    def ensure_database(self, name: str, owner: str) -> None:
        name = validate_identifier(name)
        owner = validate_identifier(owner)
        with self._admin() as conn:
            row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
            if row is None:
                conn.execute(
                    sql.SQL("CREATE DATABASE {db} OWNER {owner}").format(
                        db=sql.Identifier(name), owner=sql.Identifier(owner)
                    )
                )
            else:
                conn.execute(
                    sql.SQL("ALTER DATABASE {db} OWNER TO {owner}").format(
                        db=sql.Identifier(name), owner=sql.Identifier(owner)
                    )
                )
            # CREATE DATABASE accorde CONNECT à PUBLIC : on le retire (isolation entre entreprises).
            conn.execute(
                sql.SQL("REVOKE ALL ON DATABASE {db} FROM PUBLIC").format(db=sql.Identifier(name))
            )

    def connect(self, name: str, password: str) -> Engine:
        name = validate_identifier(name)
        u = self._url
        url = URL.create(
            "postgresql+psycopg",
            username=name,
            password=password,
            host=u.host,
            port=u.port,
            database=name,
        )
        return create_engine(url, poolclass=NullPool)

    def drop(self, name: str) -> None:
        name = validate_identifier(name)
        with self._admin() as conn:
            conn.execute(
                sql.SQL("DROP DATABASE IF EXISTS {db} WITH (FORCE)").format(db=sql.Identifier(name))
            )
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {role}").format(role=sql.Identifier(name)))
