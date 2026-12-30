"""Lectures paginées par curseur (D3) des tables ``stock_*`` pour la façade d'API (brique I2)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from vorpal.modules.stock.adapters.persistence import models as m

#: Violation d'unicité, exposée sans que la façade dépende de SQLAlchemy.
DuplicateKeyError = IntegrityError
SessionFactory = sessionmaker[Session]
#: ``(ligne, soldes de la ligne)`` -> dictionnaire ; les soldes ne sont lus que pour les articles.
Converter = Callable[[Any, Sequence[Any]], dict[str, Any]]


@dataclass(frozen=True)
class Field:
    name: str
    kind: str
    ops: frozenset[str]
    sortable: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Meta:
    version: int
    updated_at: datetime
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class Versioned:
    entity: Any
    meta: Meta


@dataclass(frozen=True)
class Listed:
    versioned: Versioned
    key: tuple[Any, ...]


@dataclass(frozen=True)
class ListResult:
    items: list[Listed]
    has_more: bool


# Aucune de ces ressources n'est versionnée (If-Match refusé) : estampille neutre et stable.
_NO_VERSION = Meta(1, datetime(1970, 1, 1, tzinfo=UTC))

_EQ = frozenset({"eq"})
_RANGE = frozenset({"eq", "gte", "lte"})


class SqlList:
    """Lecture paginée par curseur (D3) d'une table ``stock_*``."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        resource: str,
        model: Any,
        columns: dict[str, Any],
        fields: dict[str, Field],
        default_sort: tuple[tuple[str, bool], ...],
        convert: Converter,
    ) -> None:
        self.resource = resource
        self.default_sort = default_sort
        self._factory, self._model, self._columns = factory, model, columns
        self._fields, self._convert = fields, convert

    def _levels(self, session: Session, row: Any) -> Sequence[Any]:
        if self._model is not m.StockItemModel:
            return ()
        level = m.StockLevelModel
        return session.scalars(
            select(level).where(level.item_code == row.code).order_by(level.warehouse_code)
        ).all()

    def fields(self) -> dict[str, Field]:
        return self._fields

    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, Any]] = (),
        after: Sequence[Any] | None = None,
        include_deleted: bool = False,
    ) -> ListResult:
        terms = list(sort) if sort else list(self.default_sort)
        if all(name != "id" for name, _ in terms):
            terms.append(("id", terms[-1][1]))
        stmt = select(self._model)
        for name, op, value in filters:
            column = self._columns[name]
            if op == "eq":
                stmt = stmt.where(column == value)
            elif op == "gte":
                stmt = stmt.where(column >= value)
            elif op == "lte":
                stmt = stmt.where(column <= value)
            else:  # startswith
                stmt = stmt.where(column.startswith(value, autoescape=True))
        if after is not None:
            branches = []
            for i, (name, desc) in enumerate(terms):
                column = self._columns[name]
                equal = [self._columns[n] == after[j] for j, (n, _) in enumerate(terms[:i])]
                branches.append(and_(*equal, column < after[i] if desc else column > after[i]))
            stmt = stmt.where(or_(*branches))
        stmt = stmt.order_by(
            *(self._columns[n].desc() if d else self._columns[n].asc() for n, d in terms)
        ).limit(limit + 1)
        with self._factory() as session:
            rows = list(session.scalars(stmt).all())
            items = []
            for row in rows[:limit]:
                key = tuple(getattr(row, self._columns[n].key) for n, _ in terms)
                items.append(Listed(Versioned(self._convert(row, self._levels(session, row)), _NO_VERSION), key))
        return ListResult(items, len(rows) > limit)


def sql_list(factory: SessionFactory, resource: str, convert: Converter) -> SqlList:
    """``resource`` vaut ``items``, ``movements`` ou ``counts``."""
    if resource == "items":
        model = m.StockItemModel
        return SqlList(
            factory,
            "stock_items",
            model,
            {"id": model.code, "code": model.code, "is_active": model.is_active},
            {
                "id": Field("id", "id", _EQ, True),
                "code": Field("code", "string", frozenset({"eq", "startswith"}), True),
                "is_active": Field("is_active", "bool", _EQ),
            },
            (("code", False),),
            convert,
        )
    if resource == "movements":
        mv = m.StockMovementModel
        return SqlList(
            factory,
            "stock_movements",
            mv,
            {
                "id": mv.id,
                "number": mv.number,
                "movement_date": mv.movement_date,
                "item_code": mv.item_code,
                "warehouse_code": mv.warehouse_code,
            },
            {
                "id": Field("id", "id", _EQ, True),
                "number": Field("number", "string", _EQ, True),
                "movement_date": Field("movement_date", "date", _RANGE, True),
                "item_code": Field("item_code", "string", _EQ),
                "warehouse_code": Field("warehouse_code", "string", _EQ),
            },
            (("movement_date", True), ("number", True)),
            convert,
        )
    inv = m.StockInventoryModel
    return SqlList(
        factory,
        "stock_counts",
        inv,
        {
            "id": inv.id,
            "count_date": inv.count_date,
            "status": inv.status,
            "warehouse_code": inv.warehouse_code,
        },
        {
            "id": Field("id", "id", _EQ, True),
            "count_date": Field("count_date", "date", _RANGE, True),
            "status": Field(
                "status", "enum", _EQ, False, ("DRAFT", "VALIDATED", "CANCELLED")
            ),
            "warehouse_code": Field("warehouse_code", "string", _EQ),
        },
        (("count_date", True),),
        convert,
    )
