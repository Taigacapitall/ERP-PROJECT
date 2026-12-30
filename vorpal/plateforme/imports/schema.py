"""Lots d'import en zone d'attente, dans la base de CHAQUE entreprise (brique H3, ADR-052).

Version 4 du module de schéma ``plateforme`` : appliquée au provisionnement (C2) et aux entreprises existantes
par ``migrate-tenants`` (C4). Ces tables ne sont pas des tables métier : elles ne sont pas suivies par D7.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class ImportBase(DeclarativeBase):
    """Base déclarative propre : la version 1 de la Plateforme ne doit pas créer ces tables."""


class BatchRow(ImportBase):
    __tablename__ = "plateforme_import_lots"
    __table_args__ = (Index("ix_plateforme_import_lots_etat_expire", "etat", "expire_le"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    modele: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    etat: Mapped[str] = mapped_column(String(16), nullable=False)
    cree_par: Mapped[str] = mapped_column(String(64), nullable=False)
    cree_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expire_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    annule_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    format: Mapped[str] = mapped_column(String(8), nullable=False)
    empreinte_fichier: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)  # JSON : correspondance, colonnes, comptes


class LineRow(ImportBase):
    __tablename__ = "plateforme_import_lignes"
    __table_args__ = (Index("ix_plateforme_import_lignes_action", "lot_id", "action", "numero"),)

    lot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("plateforme_import_lots.id", ondelete="CASCADE"), primary_key=True
    )
    numero: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # ligne de la feuille
    action: Mapped[str] = mapped_column(String(8), nullable=False)
    cle: Mapped[str] = mapped_column(Text, nullable=False)
    libelle: Mapped[str] = mapped_column(Text, nullable=False)
    existant_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    existant_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    existant_empreinte: Mapped[str | None] = mapped_column(String(64), nullable=True)
    donnees: Mapped[str] = mapped_column(Text, nullable=False)  # JSON : ce que H4 passera au service
    differences: Mapped[str] = mapped_column(Text, nullable=False)  # JSON
    problemes: Mapped[str] = mapped_column(Text, nullable=False)  # JSON


def imports_step_4(engine: Engine) -> None:
    """Version 4 : zone d'attente des imports. Rejouable (``checkfirst``)."""
    ImportBase.metadata.create_all(engine)


class ExecutionBase(DeclarativeBase):
    """Version 5 (H4) : base séparée, la version 4 ne doit pas créer ces tables."""


class ExecutionRow(ExecutionBase):
    """Qui a confirmé un lot, quand, et comment l'exécution s'est terminée."""

    __tablename__ = "plateforme_import_executions"

    lot_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    demande_par: Mapped[str] = mapped_column(String(64), nullable=False)
    demande_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    debut_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fin_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    code_arret: Mapped[str | None] = mapped_column(String(48), nullable=True)


class JournalRow(ExecutionBase):
    """Trace par ligne (port ``executor.Journal``) : aucune donnée du fichier."""

    __tablename__ = "plateforme_import_journal"
    __table_args__ = (Index("ix_plateforme_import_journal_lot", "lot_id", "numero"),)

    cle: Mapped[str] = mapped_column(String(128), primary_key=True)
    lot_id: Mapped[str] = mapped_column(String(36), nullable=False)
    numero: Mapped[int] = mapped_column(Integer, nullable=False)
    etat: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    maj_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def imports_step_5(engine: Engine) -> None:
    """Version 5 : suivi d'exécution et journal par ligne. Rejouable (``checkfirst``)."""
    ExecutionBase.metadata.create_all(engine)
