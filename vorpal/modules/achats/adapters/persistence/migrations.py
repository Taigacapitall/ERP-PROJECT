"""Migrations versionnees du schema de persistance du module Achats."""

from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from vorpal.core.db import Base, SchemaMigrationManager
from vorpal.modules.achats.adapters.persistence import models as _models

ACHATS_SCHEMA_VERSION = 3


def _migrate_v1(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def _migrate_v2(engine: Engine) -> None:
    """I1 : factures fournisseurs (table ajoutée, rien n'est modifié)."""
    _models.SupplierInvoiceModel.metadata.tables["achats_supplier_invoices"].create(engine, checkfirst=True)


def _migrate_v3(engine: Engine) -> None:
    """Lignes « non stockées » et choix de TVA (colonnes ajoutées, lignes existantes inchangées)."""
    table = "achats_purchase_order_lines"
    present = {column["name"] for column in inspect(engine).get_columns(table)}
    columns = {"stocked": "BOOLEAN NOT NULL DEFAULT TRUE", "vat_code": "VARCHAR(32)"}
    with engine.begin() as connection:  # base neuve : la version 1 crée déjà les colonnes
        for name, definition in columns.items():
            if name not in present:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))


ACHATS_MIGRATIONS: dict[int, object] = {
    1: _migrate_v1,
    2: _migrate_v2,
    3: _migrate_v3,
}


def apply_achats_migrations(engine: Engine) -> int:
    """Applique les migrations du module Achats via SchemaMigrationManager."""
    manager = SchemaMigrationManager(engine)
    return manager.apply("achats", {1: _migrate_v1, 2: _migrate_v2, 3: _migrate_v3})
