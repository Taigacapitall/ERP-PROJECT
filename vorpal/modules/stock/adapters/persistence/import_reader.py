"""Lecture des articles existants pour l'aperçu d'un import (brique H3). Lecture seule, types simples."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.modules.stock.adapters.persistence.models import StockItemModel
from vorpal.modules.stock.domain.values import MAX_MAGNITUDE, MAX_QUANTITY_DECIMALS
from vorpal.modules.stock.settings import StockSettings

_COLUMNS = ("code", "name", "unit", "category")


def _plain(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


class ItemImportReader:
    def __init__(self, session_factory: sessionmaker[Session], settings: StockSettings) -> None:
        self._sessions = session_factory
        self._settings = settings

    def record(self, record_id: str) -> dict[str, Any] | None:
        found = self.records(record_id)
        return found[0] if found else None

    def records(self, only: str | None = None) -> list[dict[str, Any]]:
        table = StockItemModel.__table__
        query = select(table).order_by(table.c.code)
        if only is not None:
            query = query.where(table.c.code == only)
        with self._sessions() as session:
            return [
                {
                    "id": row.code,
                    "deleted": False,
                    "active": bool(row.is_active),
                    "version": None,
                    "values": {
                        "name": row.name, "unit": row.unit, "category": row.category,
                        "currency": str(getattr(row.currency, "value", row.currency)),
                        "quantity_decimals": str(row.quantity_decimals),
                        "reorder_threshold": _plain(row.reorder_threshold),
                    },
                    "contacts": [],
                }
                for row in session.execute(query)
            ]

    def defaults(self) -> dict[str, str]:
        return {
            "unit": self._settings.default_unit,
            "currency": self._settings.default_currency.value,
            "quantity_decimals": str(self._settings.default_quantity_decimals),
        }

    def limits(self) -> dict[str, int]:
        columns = StockItemModel.__table__.c
        lengths = {name: getattr(columns[name].type, "length", None) for name in _COLUMNS}
        return {
            **{field: length for field, length in lengths.items() if length},
            "max_quantity_decimals": MAX_QUANTITY_DECIMALS,
            "max_quantity": int(MAX_MAGNITUDE),
        }
