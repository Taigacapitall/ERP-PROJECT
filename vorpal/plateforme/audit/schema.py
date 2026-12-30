"""Tables d'audit et d'événements, dans la base de CHAQUE entreprise (brique G1).

Ce ne sont pas des tables de la base de contrôle : le provisionnement (C2) appelle
``apply_schema`` sur la base de l'entreprise, avec le ``SchemaMigrationManager`` du Core (inchangé),
sous le nom de module ``plateforme``. Les briques suivantes (F1 : agrégats) ajouteront les versions
2, 3... de ce même module.

Les horodatages sont stockés tels qu'ils sont hachés (texte ISO 8601), pour que la chaîne SHA-256
du Core se revérifie à l'identique après relecture, quel que soit le moteur SQL.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    insert,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from vorpal.core.audit import GENESIS_HASH
from vorpal.core.db import MigrationStep, SchemaMigrationManager
from vorpal.plateforme.audit.changes import changes_step_2
from vorpal.plateforme.dashboard.schema import projection_step_3
from vorpal.plateforme.imports.schema import imports_step_4, imports_step_5

MODULE_NAME = "plateforme"
BigId = BigInteger().with_variant(Integer(), "sqlite")


class TenantBase(DeclarativeBase):
    """Base déclarative des tables Plateforme d'une base d'entreprise."""


class AuditRow(TenantBase):
    __tablename__ = "plateforme_audit"
    __table_args__ = (UniqueConstraint("entry_hash", name="uq_plateforme_audit_entry_hash"),)

    seq: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=False)
    horodatage: Mapped[str] = mapped_column(String(40), nullable=False)
    utilisateur: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    entite: Mapped[str] = mapped_column(Text, nullable=False)
    entite_id: Mapped[str] = mapped_column(Text, nullable=False)
    avant: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON canonique
    apres: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON canonique
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditHead(TenantBase):
    """Tête de chaîne (une seule ligne) : sérialise les écritures et détecte une troncature."""

    __tablename__ = "plateforme_audit_tete"
    __table_args__ = (CheckConstraint("id = 1", name="ck_plateforme_audit_tete_unique"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    seq: Mapped[int] = mapped_column(BigId, nullable=False)
    dernier_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class EventRow(TenantBase):
    __tablename__ = "plateforme_evenements"
    __table_args__ = (
        UniqueConstraint("id", name="uq_plateforme_evenements_id"),
        Index("ix_plateforme_evenements_type_seq", "type", "seq"),
    )

    seq: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(200), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)  # JSON canonique
    survenu_le: Mapped[str] = mapped_column(String(40), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_module: Mapped[str | None] = mapped_column(String(200), nullable=True)


_PG_FUNCTION = """
CREATE FUNCTION plateforme_ajout_seul() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'journal d audit en ajout seul';
END;
$$ LANGUAGE plpgsql
"""
_PG_TRIGGER = (
    "CREATE TRIGGER plateforme_audit_ajout_seul BEFORE UPDATE OR DELETE ON plateforme_audit "
    "FOR EACH ROW EXECUTE FUNCTION plateforme_ajout_seul()"
)
_SQLITE_TRIGGERS = tuple(
    f"CREATE TRIGGER plateforme_audit_pas_{verb.lower()} BEFORE {verb} ON plateforme_audit "
    "BEGIN SELECT RAISE(ABORT, 'journal d audit en ajout seul'); END"
    for verb in ("UPDATE", "DELETE")
)


def _step_1(engine: Engine) -> None:
    """Version 1 : audit chaîné (ajout seul, garanti par la base) et magasin d'événements."""
    TenantBase.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(AuditHead).values(id=1, seq=0, dernier_hash=GENESIS_HASH))
        if engine.dialect.name == "postgresql":
            conn.execute(text(_PG_FUNCTION))
            conn.execute(text(_PG_TRIGGER))
        elif engine.dialect.name == "sqlite":
            for statement in _SQLITE_TRIGGERS:
                conn.execute(text(statement))
        else:
            raise NotImplementedError(f"Moteur SQL non pris en charge : {engine.dialect.name}")


TENANT_MIGRATIONS: dict[int, MigrationStep] = {1: _step_1, 2: changes_step_2, 3: projection_step_3, 4: imports_step_4, 5: imports_step_5}
#: Version du schéma Plateforme exigée par ``TenantRuntime`` (D7 : journal des changements).
LATEST_TENANT_VERSION = max(TENANT_MIGRATIONS)


def apply_schema(engine: Engine) -> int:
    """Applique les migrations Plateforme d'une base d'entreprise ; renvoie la version atteinte."""
    return SchemaMigrationManager(engine).apply(MODULE_NAME, TENANT_MIGRATIONS)
