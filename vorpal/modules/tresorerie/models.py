"""Tables ``treasury_*``. Les montants sont des entiers en centièmes : les sommes sont exactes.

Un mouvement n'est jamais supprimé ; seul un mouvement EN ATTENTE peut changer (approbation ou
rejet). La règle est tenue par la base elle-même (déclencheurs), pas seulement par le code.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Mapped, mapped_column

from vorpal.core.db import Base, SchemaMigrationManager


class AccountModel(Base):
    __tablename__ = "treasury_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AttachmentModel(Base):
    __tablename__ = "treasury_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    filename: Mapped[str] = mapped_column(String(160), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class MovementModel(Base):
    __tablename__ = "treasury_movements"
    __table_args__ = (
        Index("ix_treasury_movements_account", "account_id", "status"),
        Index("ix_treasury_movements_date", "movement_date"),
        Index("ix_treasury_movements_source", "source_type", "source_id"),
        Index("ix_treasury_movements_group", "group_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    group_id: Mapped[str] = mapped_column(String(36), nullable=False)  # les deux jambes d'un transfert
    account_id: Mapped[str] = mapped_column(ForeignKey("treasury_accounts.id"), nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)  # IN / OUT
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    movement_date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    counterparty: Mapped[str] = mapped_column(String(255), nullable=False)
    counterparty_id: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)  # PENDING / VALIDATED / REJECTED
    decided_by: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(64))
    source_key: Mapped[str | None] = mapped_column(String(96), unique=True)  # anti-doublon
    settled_minor: Mapped[int | None] = mapped_column(BigInteger)  # montant réglé sur la facture
    settled_currency: Mapped[str | None] = mapped_column(String(3))
    reverses_id: Mapped[str | None] = mapped_column(String(36), index=True)
    attachment_id: Mapped[str | None] = mapped_column(ForeignKey("treasury_attachments.id"))


class SettingsModel(Base):
    """Une seule ligne : les seuils de l'entreprise, et un compteur qui sérialise les écritures."""

    __tablename__ = "treasury_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    approval_usd: Mapped[int | None] = mapped_column(BigInteger)
    approval_cdf: Mapped[int | None] = mapped_column(BigInteger)
    receipt_usd: Mapped[int | None] = mapped_column(BigInteger)
    receipt_cdf: Mapped[int | None] = mapped_column(BigInteger)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ClosingModel(Base):
    __tablename__ = "treasury_closings"
    __table_args__ = (UniqueConstraint("account_id", "closing_date", name="uq_treasury_closing_day"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("treasury_accounts.id"), nullable=False)
    closing_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    expected_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    counted_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    counted_by: Mapped[str] = mapped_column(String(255), nullable=False)
    counted_by_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text)
    explained_by: Mapped[str | None] = mapped_column(String(255))


class StatementLineModel(Base):
    """Ligne d'un relevé importé. Donnée externe : elle ne change aucun solde."""

    __tablename__ = "treasury_statement_lines"
    __table_args__ = (UniqueConstraint("account_id", "fingerprint", name="uq_treasury_statement_line"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("treasury_accounts.id"), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    line_date: Mapped[date] = mapped_column(Date, nullable=False)
    direction: Mapped[str] = mapped_column(String(3), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference: Mapped[str] = mapped_column(String(96), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    filename: Mapped[str] = mapped_column(String(160), nullable=False)
    imported_by: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


_TABLE = "treasury_movements"
_SQLITE_GUARDS = (
    f"""CREATE TRIGGER IF NOT EXISTS treasury_no_delete BEFORE DELETE ON {_TABLE}
        BEGIN SELECT RAISE(ABORT, 'Mouvement immuable'); END""",
    f"""CREATE TRIGGER IF NOT EXISTS treasury_no_update BEFORE UPDATE ON {_TABLE}
        WHEN OLD.status <> 'PENDING' OR NEW.amount_minor <> OLD.amount_minor
          OR NEW.account_id <> OLD.account_id OR NEW.direction <> OLD.direction
        BEGIN SELECT RAISE(ABORT, 'Mouvement immuable'); END""",
)
_POSTGRES_GUARDS = (
    """CREATE OR REPLACE FUNCTION treasury_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'UPDATE' THEN
            IF OLD.status = 'PENDING' AND NEW.amount_minor = OLD.amount_minor
               AND NEW.account_id = OLD.account_id AND NEW.direction = OLD.direction THEN
                RETURN NEW;
            END IF;
        END IF;
        RAISE EXCEPTION 'Mouvement immuable';
    END $$""",
    f"DROP TRIGGER IF EXISTS treasury_guard ON {_TABLE}",
    f"""CREATE TRIGGER treasury_guard BEFORE UPDATE OR DELETE ON {_TABLE}
        FOR EACH ROW EXECUTE FUNCTION treasury_immutable()""",
)


def _migrate_v1(engine: Engine) -> None:
    models = (AccountModel, AttachmentModel, MovementModel, SettingsModel, ClosingModel)
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[m.__tablename__] for m in models])
    guards = _POSTGRES_GUARDS if engine.dialect.name == "postgresql" else _SQLITE_GUARDS
    with engine.begin() as connection:
        for statement in guards:
            connection.exec_driver_sql(statement)
        if connection.execute(text("SELECT COUNT(*) FROM treasury_settings")).scalar() == 0:
            connection.execute(text("INSERT INTO treasury_settings (id, version) VALUES (1, 0)"))


def _migrate_v2(engine: Engine) -> None:
    Base.metadata.create_all(engine, tables=[Base.metadata.tables[StatementLineModel.__tablename__]])


def apply_treasury_migrations(engine: Engine) -> int:
    return SchemaMigrationManager(engine).apply("tresorerie", {1: _migrate_v1, 2: _migrate_v2})
