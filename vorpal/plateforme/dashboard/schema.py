"""Version 3 du schéma Plateforme d'une base d'entreprise : tables de projection (F1).

Additive et idempotente. ``Numeric(20,4)`` sur PostgreSQL ; texte sur SQLite, dont le type NUMERIC
passerait par des flottants. Les sommes sont calculées en ``Decimal`` par Python."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, Date, DateTime, Integer, Numeric, String, Text
from sqlalchemy.engine import Dialect, Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

BigId = BigInteger().with_variant(Integer(), "sqlite")


class Amount(TypeDecorator[Decimal]):
    impl = Numeric(20, 4)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> Any:
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(32))
        return dialect.type_descriptor(Numeric(20, 4))

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Any:
        if value is None:
            return None
        return str(value) if dialect.name == "sqlite" else value

    def process_result_value(self, value: Any, dialect: Dialect) -> Decimal | None:
        return None if value is None else Decimal(str(value)).quantize(Decimal("0.0001"))


class ProjectionBase(DeclarativeBase):
    pass


class ProjectorState(ProjectionBase):
    __tablename__ = "plateforme_projecteurs"

    nom: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0 : jamais construit
    curseur: Mapped[int] = mapped_column(BigId, nullable=False, default=0)
    purges: Mapped[int] = mapped_column(BigId, nullable=False, default=0)
    derniere_erreur: Mapped[str | None] = mapped_column(Text, nullable=True)
    maj_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconstruit_le: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Inbox(ProjectionBase):
    __tablename__ = "plateforme_projection_recus"

    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    evenement_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    seq: Mapped[int] = mapped_column(BigId, nullable=False, index=True)


class Ledger(ProjectionBase):
    """Ce que chaque entité a apporté : permet de le retirer avant d'ajouter la nouvelle valeur."""

    __tablename__ = "plateforme_projection_contributions"

    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    contributions: Mapped[str] = mapped_column(Text, nullable=False)  # JSON, montants en chaînes
    liens: Mapped[str] = mapped_column(Text, nullable=False)


class Aggregate(ProjectionBase):
    __tablename__ = "plateforme_agregats"

    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    mesure: Mapped[str] = mapped_column(String(64), primary_key=True)
    jour: Mapped[date] = mapped_column(Date, primary_key=True)
    devise: Mapped[str] = mapped_column(String(3), primary_key=True)
    dimension: Mapped[str] = mapped_column(String(128), primary_key=True)
    montant: Mapped[Decimal] = mapped_column(Amount, nullable=False)
    nombre: Mapped[int] = mapped_column(Integer, nullable=False)


class Reject(ProjectionBase):
    __tablename__ = "plateforme_projection_rejets"

    projecteur: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    seq: Mapped[int] = mapped_column(BigId, nullable=False)
    erreur: Mapped[str] = mapped_column(String(500), nullable=False)
    essais: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def projection_step_3(engine: Engine) -> None:
    with engine.begin() as conn:
        ProjectionBase.metadata.create_all(conn)
