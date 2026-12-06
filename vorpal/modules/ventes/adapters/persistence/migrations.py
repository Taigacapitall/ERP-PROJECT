"""Migrations de schema versionnees pour le module Ventes (uniquement tables ventes_*)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import DateTime, TextClause, bindparam, inspect, text
from sqlalchemy.engine import Engine

from vorpal.core import Base
from vorpal.modules.ventes.adapters.persistence import models as _models  # noqa: F401


def create_schema_v1(engine: Engine) -> None:
    """Cree uniquement les tables ventes_* de maniere idempotente."""
    ventes_tables = [
        table
        for table in Base.metadata.sorted_tables
        if table.name.startswith("ventes_")
    ]
    Base.metadata.create_all(bind=engine, tables=ventes_tables, checkfirst=True)


#: Tables synchronisables (D3) : clients, paiements, factures (brouillons inclus).
SYNC_TABLES: tuple[str, ...] = ("ventes_customers", "ventes_payments", "ventes_invoices")

#: Index ajoutes par D3 : (nom, table, colonnes).
SYNC_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("ix_ventes_customers_name_id", "ventes_customers", "name, id"),
    ("ix_ventes_customers_updated_at_id", "ventes_customers", "updated_at, id"),
    ("ix_ventes_invoices_invoice_date_id", "ventes_invoices", "invoice_date, id"),
    ("ix_ventes_invoices_updated_at_id", "ventes_invoices", "updated_at, id"),
    ("ix_ventes_payments_payment_date_id", "ventes_payments", "payment_date, id"),
    ("ix_ventes_payments_updated_at_id", "ventes_payments", "updated_at, id"),
)

_SYNC_COLUMNS = ("version", "updated_at", "deleted_at")


def _stamp_update(table: str) -> TextClause:
    """UPDATE de `updated_at` avec un parametre type : sans type, sqlite3 emploie son adaptateur de
    datetime par defaut (deprecie depuis Python 3.12) ; typee, la valeur est ecrite comme celle de l'ORM."""
    return text(f"UPDATE {table} SET updated_at = :stamp").bindparams(
        bindparam("stamp", type_=DateTime(timezone=True))
    )


def add_sync_columns_v2(engine: Engine) -> None:
    """D3 : ajoute `version`, `updated_at`, `deleted_at` et les index de pagination.

    Additive et idempotente : une base creee apres D3 possede deja les colonnes (create_all), une base
    historique les recoit ici. Les lignes existantes prennent version=1 et updated_at = date de migration.
    """
    inspector = inspect(engine)
    postgres = engine.dialect.name == "postgresql"
    stamp = datetime.now(UTC)
    with engine.begin() as conn:
        for table in SYNC_TABLES:
            present = {col["name"] for col in inspector.get_columns(table)}
            if "version" not in present:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN version INTEGER NOT NULL DEFAULT 1"))
            if "updated_at" not in present:
                if postgres:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"))
                    conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN updated_at DROP DEFAULT"))
                else:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN updated_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'")
                    )
                    conn.execute(_stamp_update(table), {"stamp": stamp})
            if "deleted_at" not in present:
                kind = "TIMESTAMPTZ" if postgres else "DATETIME"
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN deleted_at {kind}"))
        for name, table, columns in SYNC_INDEXES:
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})"))


def downgrade_sync_columns_v2(engine: Engine) -> None:
    """Retour arriere manuel de l'etape 2 (le gestionnaire de schema ne sait pas descendre).

    DESTRUCTIF : supprime les colonnes de synchronisation (donc les suppressions logiques). A n'utiliser
    qu'apres sauvegarde, puis remettre la version du module `ventes` a 1 dans `vorpal_schema_versions`.
    """
    with engine.begin() as conn:
        for name, _table, _columns in SYNC_INDEXES:
            conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        for table in SYNC_TABLES:
            for column in _SYNC_COLUMNS:
                conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))


#: Tables synchronisables ajoutees par D5 : devis et commandes (lecture paginee, version reelle).
SYNC_TABLES_V3: tuple[str, ...] = ("ventes_quotes", "ventes_orders")

#: Index ajoutes par D5 : (nom, table, colonnes).
SYNC_INDEXES_V3: tuple[tuple[str, str, str], ...] = (
    ("ix_ventes_quotes_quote_date_id", "ventes_quotes", "quote_date, id"),
    ("ix_ventes_quotes_updated_at_id", "ventes_quotes", "updated_at, id"),
    ("ix_ventes_orders_order_date_id", "ventes_orders", "order_date, id"),
    ("ix_ventes_orders_updated_at_id", "ventes_orders", "updated_at, id"),
)


def add_sync_columns_v3(engine: Engine) -> None:
    """D5 : ajoute `version`, `updated_at`, `deleted_at` et les index de pagination aux devis et commandes.

    Additive et idempotente (meme principe que l'etape 2) : une base creee apres D5 possede deja les
    colonnes (create_all), une base historique les recoit ici avec version=1 et updated_at = date de
    migration. Aucune donnee existante n'est modifiee.
    """
    inspector = inspect(engine)
    postgres = engine.dialect.name == "postgresql"
    stamp = datetime.now(UTC)
    # Colonnes lues AVANT d'ouvrir la transaction d'ecriture : sur SQLite en memoire l'inspecteur partage la
    # connexion, et la fermer pendant la transaction annulerait (rollback) les ALTER deja executes.
    columns_of = {t: {col["name"] for col in inspector.get_columns(t)} for t in SYNC_TABLES_V3}
    with engine.begin() as conn:
        for table in SYNC_TABLES_V3:
            present = columns_of[table]
            if "version" not in present:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN version INTEGER NOT NULL DEFAULT 1"))
            if "updated_at" not in present:
                if postgres:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"))
                    conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN updated_at DROP DEFAULT"))
                else:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN updated_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'")
                    )
                    conn.execute(_stamp_update(table), {"stamp": stamp})
            if "deleted_at" not in present:
                kind = "TIMESTAMPTZ" if postgres else "DATETIME"
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN deleted_at {kind}"))
        for name, table, columns in SYNC_INDEXES_V3:
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})"))


def downgrade_sync_columns_v3(engine: Engine) -> None:
    """Retour arriere manuel de l'etape 3 (DESTRUCTIF : supprime version, updated_at, deleted_at).

    A n'utiliser qu'apres sauvegarde, puis remettre la version du module `ventes` a 2 dans
    `vorpal_schema_versions`.
    """
    with engine.begin() as conn:
        for name, _table, _columns in SYNC_INDEXES_V3:
            conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        for table in SYNC_TABLES_V3:
            for column in _SYNC_COLUMNS:
                conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))


MIGRATIONS: dict[int, Callable[[Engine], None]] = {
    1: create_schema_v1,
    2: add_sync_columns_v2,
    3: add_sync_columns_v3,
}
