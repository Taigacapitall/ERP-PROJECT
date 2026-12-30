"""Lecture des fournisseurs existants pour l'aperçu d'un import (brique H3). Lecture seule, types simples."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.money import Currency
from vorpal.modules.achats.adapters.persistence.models import SupplierModel

_COLUMNS = {"code": "id", "name": "name", "nif": "nif", "rccm": "rccm", "address": "address"}
#: Valeurs par défaut de la signature de ``SupplierService.create_supplier`` (un test les compare).
DEFAULT_PAYMENT_DAYS = 30
DEFAULT_CURRENCY = Currency.USD


class SupplierImportReader:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    def record(self, record_id: str) -> dict[str, Any] | None:
        found = self.records(record_id)
        return found[0] if found else None

    def records(self, only: str | None = None) -> list[dict[str, Any]]:
        table = SupplierModel.__table__
        query = select(table).order_by(table.c.id)
        if only is not None:
            query = query.where(table.c.id == only)
        with self._sessions() as session:
            return [
                {
                    "id": row.id,
                    "deleted": False,
                    "active": bool(row.is_active),
                    "version": None,
                    "values": {
                        "name": row.name, "nif": row.nif, "rccm": row.rccm, "address": row.address,
                        "payment_terms_days": str(row.payment_terms_days),
                        "preferred_currency": str(getattr(row.preferred_currency, "value", row.preferred_currency)),
                    },
                    "contacts": [
                        {part: item.get(part) or None for part in ("name", "email", "phone", "role")}
                        for item in json.loads(row.contacts_json or "[]")
                    ],
                }
                for row in session.execute(query)
            ]

    def defaults(self) -> dict[str, str]:
        return {"payment_terms_days": str(DEFAULT_PAYMENT_DAYS), "preferred_currency": DEFAULT_CURRENCY.value}

    def limits(self) -> dict[str, int]:
        columns = SupplierModel.__table__.c
        lengths = {field: getattr(columns[name].type, "length", None) for field, name in _COLUMNS.items()}
        return {field: length for field, length in lengths.items() if length}
