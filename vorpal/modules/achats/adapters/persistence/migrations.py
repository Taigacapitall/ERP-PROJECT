"""Migrations versionnees du schema de persistance du module Achats."""

from __future__ import annotations

from sqlalchemy.engine import Engine

from vorpal.core.db import Base, SchemaMigrationManager
from vorpal.modules.achats.adapters.persistence import models as _models

ACHATS_SCHEMA_VERSION = 2


def _migrate_v1(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def _migrate_v2(engine: Engine) -> None:
    """I1 : factures fournisseurs (table ajoutée, rien n'est modifié)."""
    _models.SupplierInvoiceModel.metadata.tables["achats_supplier_invoices"].create(engine, checkfirst=True)


ACHATS_MIGRATIONS: dict[int, object] = {
    1: _migrate_v1,
    2: _migrate_v2,
}


def apply_achats_migrations(engine: Engine) -> int:
    """Applique les migrations du module Achats via SchemaMigrationManager."""
    manager = SchemaMigrationManager(engine)
    return manager.apply("achats", {1: _migrate_v1, 2: _migrate_v2})
