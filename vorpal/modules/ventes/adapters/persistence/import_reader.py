"""Lecture des clients existants pour l'aperçu d'un import (brique H3). Lecture seule, types simples."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.modules.ventes.adapters.persistence.models import CustomerModel
from vorpal.modules.ventes.settings import SalesSettings

_COLUMNS = {
    "code": "id", "name": "name", "nif": "nif", "rccm": "rccm", "address": "address",
    "payment_terms_label": "payment_terms_label",
}  # fmt: skip


class CustomerImportReader:
    def __init__(self, session_factory: sessionmaker[Session], settings: SalesSettings) -> None:
        self._sessions = session_factory
        self._settings = settings

    def record(self, record_id: str) -> dict[str, Any] | None:
        found = self.records(record_id)
        return found[0] if found else None

    def records(self, only: str | None = None) -> list[dict[str, Any]]:
        table = CustomerModel.__table__
        query = select(table).order_by(table.c.id)
        if only is not None:
            query = query.where(table.c.id == only)
        with self._sessions() as session:
            return [
                {
                    "id": row.id,
                    "deleted": row.deleted_at is not None,
                    "active": bool(row.is_active),
                    "version": row.version,
                    "values": {
                        "name": row.name, "nif": row.nif, "rccm": row.rccm, "address": row.address,
                        "payment_terms_days": str(row.payment_terms_days),
                        "payment_terms_label": row.payment_terms_label,
                        "preferred_currency": str(getattr(row.preferred_currency, "value", row.preferred_currency)),
                    },
                    "contacts": [
                        {part: item.get(part) for part in ("name", "email", "phone", "role")}
                        for item in json.loads(row.contacts_json or "[]")
                    ],
                }
                for row in session.execute(query)
            ]

    def defaults(self) -> dict[str, str]:
        return {
            "payment_terms_days": str(self._settings.default_payment_terms_days),
            "preferred_currency": self._settings.default_currency.value,
        }

    def limits(self) -> dict[str, int]:
        columns = CustomerModel.__table__.c
        lengths = {field: getattr(columns[name].type, "length", None) for field, name in _COLUMNS.items()}
        return {field: length for field, length in lengths.items() if length}
